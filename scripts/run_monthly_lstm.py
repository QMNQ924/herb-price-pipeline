"""Extend a frozen monthly comparison with LSTMs and a matched peer ablation."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from multiprocessing import get_context
from datetime import datetime, timezone
from importlib.metadata import distribution
import json
from pathlib import Path
import platform
import shutil
import sys

import numpy as np
import pandas as pd

from run_monthly_comparison import (
    create_output, file_hash, load_inputs, select_candidates, table,
    verify_unchanged,
)
from herb_price_pipeline.training.monthly_baseline import IDENTITY
from herb_price_pipeline.training.monthly_models import (
    FEATURE_COLUMNS, KEY_COLUMNS, evaluate_predictions, prepare_samples,
)


CANDIDATES = {
    f'lstm_h8_e{epochs}': dict(hidden_size=8, epochs=epochs, lr=0.01, seed=20261110)
    for epochs in (40, 80)
}
MODELS = ('lstm_univariate', 'lstm_multivariate')
ABLATION = 'lstm_peer_ablation'


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def write_csv(output, name, frame):
    frame.to_csv(Path(output) / f'{name}.csv', index=False, encoding='utf-8-sig', float_format='%.17g')


def verify_loaded_source(project):
    import herb_price_pipeline
    from herb_price_pipeline.code_identity import source_tree_sha256

    expected = (Path(project) / 'src/herb_price_pipeline').resolve()
    if Path(herb_price_pipeline.__file__).resolve().parent != expected:
        raise ValueError('imported package differs from the script source tree')
    if herb_price_pipeline.IMPORTED_SOURCE_TREE_SHA256 != source_tree_sha256(expected):
        raise ValueError('package source changed after import')


def runtime_versions():
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    pending = ['torch', 'numpy', 'pandas', 'fastapi', 'pydantic', 'sqlalchemy', 'packaging']
    versions = {}
    while pending:
        name = canonicalize_name(pending.pop())
        if name in versions:
            continue
        installed = distribution(name)
        versions[name] = installed.version
        for text in installed.requires or []:
            requirement = Requirement(text)
            if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
                pending.append(requirement.name)
    return dict(sorted(versions.items()), python=platform.python_version())


def verify_source(source):
    source = Path(source).resolve()
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('status') != 'complete':
        raise ValueError('reference batch must be complete')
    hashes = dict(manifest['artifacts_sha256'])
    for name, expected in hashes.items():
        path = (source / name).resolve()
        if not path.is_relative_to(source) or path == source:
            raise ValueError(f'invalid reference artifact path: {name}')
        if file_hash(path) != expected:
            raise ValueError(f'reference artifact hash mismatch: {name}')
    hashes['manifest.json'] = file_hash(source / 'manifest.json')
    return hashes


def validate_common(samples, common):
    expected = samples[samples.eligible & samples.split.isin(['validation', 'test'])]
    expected = expected.set_index(KEY_COLUMNS).sort_index()
    actual = common.set_index(KEY_COLUMNS).sort_index()
    if not expected.index.equals(actual.index) or actual.index.duplicated().any():
        raise ValueError('common sample keys changed')
    for column in ['actual', 'origin_price', *FEATURE_COLUMNS]:
        if not np.allclose(expected[column].to_numpy(float), actual[column].to_numpy(float),
                           atol=1e-8, rtol=0):
            raise ValueError(f'common sample {column} changed')
    for column in IDENTITY[1:] + ['window_start', 'window_end']:
        if not expected[column].fillna('').equals(actual[column].fillna('')):
            raise ValueError(f'common sample identity/window changed: {column}')


def ablation_table(summary):
    keys = ['split', 'horizon_months']
    fields = keys + ['n', 'mae', 'macro_mape_pct', 'direction_accuracy_pct']
    full = summary[summary.model == 'lstm_multivariate'][fields]
    ablated = summary[summary.model == ABLATION][fields]
    merged = full.merge(ablated, on=keys, suffixes=('_full', '_ablation'), validate='one_to_one')
    if len(merged) != len(full) or len(merged) != len(ablated) or not merged.n_full.eq(merged.n_ablation).all():
        raise ValueError('ablation sample counts disagree')
    return pd.DataFrame(dict(
        split=merged.split, horizon_months=merged.horizon_months, n=merged.n_full,
        full_mae=merged.mae_full, ablation_mae=merged.mae_ablation,
        mae_improvement_pct=100 * (1 - merged.mae_full / merged.mae_ablation.replace(0, np.nan)),
        full_macro_mape_pct=merged.macro_mape_pct_full,
        ablation_macro_mape_pct=merged.macro_mape_pct_ablation,
        direction_gain_pp=merged.direction_accuracy_pct_full - merged.direction_accuracy_pct_ablation,
    ))


def training_pool(workers):
    """Use isolated RNGs and one torch thread per worker, with no pool by default."""
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError("workers must be an integer in 1..4")
    if workers == 1:
        return nullcontext()
    return ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"))


def _fit_one(job):
    import torch
    from herb_price_pipeline.training.monthly_lstm import fit_predict, predict_checkpoint

    data, key, model, candidate_id, params, output = job
    # Spawn deserializes dictionary keys as fresh strings. Restore the shared
    # metadata field names so torch.save emits the same pickle as the parent.
    if isinstance(data, dict):
        data = {sys.intern(name): value for name, value in data.items()}
    diagnostic = dict(zip(KEY_COLUMNS, key), model=model, candidate_id=candidate_id)
    try:
        result = fit_predict(data, model, params)
        relative = Path('weights') / model / candidate_id / str(diagnostic['horizon_months']) / (
            f"{diagnostic['series_id']}_{diagnostic['origin_month']}.pt")
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        torch.save(result['checkpoint'], target)
        reloaded = predict_checkpoint(torch.load(target, map_location='cpu', weights_only=True))
        if not np.isclose(reloaded, result['prediction'], rtol=0, atol=1e-8):
            raise ValueError('checkpoint reloaded prediction mismatch')
        diagnostic.update(result['diagnostic'])
        diagnostic.update(prediction=result['prediction'], weight_path=relative.as_posix(),
                          weight_sha256=file_hash(target), reload_difference=abs(reloaded - result['prediction']),
                          status='ok', error='')
    except (ValueError, RuntimeError, FloatingPointError, OverflowError) as exc:
        diagnostic.update(status='failed', error=f'{type(exc).__name__}: {exc}')
    return diagnostic


def predict_batch(data_by_key, subset, model, candidate_id, params, output, diagnostics, *, pool=None):
    rows = []
    samples = subset.to_dict('records')
    keys = [tuple(sample[name] for name in KEY_COLUMNS) for sample in samples]
    jobs = ((data_by_key[key], key, model, candidate_id, params, output) for key in keys)
    # Ordered map preserves the input order independently of worker completion.
    results = map(_fit_one, jobs) if pool is None else pool.map(_fit_one, jobs)
    for sample, diagnostic in zip(samples, results, strict=True):
        if diagnostic['status'] == 'ok':
            rows.append(dict(sample, model=model, candidate_id=candidate_id, prediction=diagnostic['prediction']))
        diagnostics.append(diagnostic)
    write_json(output / 'fit_diagnostics.json', diagnostics)
    return pd.DataFrame(rows)


def write_report(output, summary, ablation, chosen):
    test = summary[summary.split == 'test'].sort_values(['horizon_months', 'model'])
    columns = dict(model='模型', horizon_months='月步长', n='样本数', mae='MAE', rmse='RMSE',
                   macro_mape_pct='等权MAPE%', direction_accuracy_pct='方向准确率%',
                   changed_mae='变价MAE', mae_improvement_pct='相对最近值MAE改善%')
    abl_columns = dict(horizon_months='月步长', n='样本数', full_mae='关联模型MAE',
                       ablation_mae='消融MAE', mae_improvement_pct='关联输入MAE改善%',
                       direction_gain_pp='方向改善百分点')
    text = f'''# 8味月度 LSTM、基线对照与关联特征消融

## 测试期结果

{table(test, columns)}

六种方法使用相同的8味序列、起点和目标。第1个月有72条测试预测，第3个月有56条。负改善表示误差增加。报价重量单位仍未知，MAE沿用原始价格数值，结合分药材和等权MAPE判断。

## 关联特征消融

{table(ablation[ablation.split == 'test'], abl_columns)}

`lstm_multivariate` 是多品种价格输入的多变量LSTM，每个目标药材分别拟合。`lstm_peer_ablation` 保持相同3通道网络、训练样本、初始化、轮数和优化器，将标准化后的两个关联通道置零后重新训练。正改善表示加入关联价格后误差降低。单变量LSTM使用1通道，独立在验证期选参。

## 固定方法

- 输入为连续12个完整日历月。关联药材从其余7味中选2个，使用2020—2024相邻完整月的对数变化Pearson相关，按绝对相关降序和序列ID升序选取。缺月两侧收益均排除，全部候选与入选关系见peer_selection.csv。
- 每个药材、每个步长、每个预测起点从头拟合。训练标签必须在当前起点之前或当月已经结束。逐次拟合的通道标准化和目标标准化仅用当次训练样本，数据不跨缺月拼接。未来目标的对数变化作为监督标签，价格由起点价乘指数输出还原。
- 单层8隐藏单元、CPU单线程、固定种子20261110、全批次Adam、学习率0.01。候选40/80轮按2025逐序列等权MAPE选定。消融复用多变量选定的参数。
- 固定网络参数如下。

```json
{json.dumps(chosen, ensure_ascii=False, indent=2)}
```

## 证据与限制

- 原三模型预测来自已核验冻结批次，在共同样本上重新计分。来源快照包含后续修订，历史真实发布时间未核实，此处属于回顾性日历回测。
- 2026结果在此前研究中已被查看。本轮候选、关联筛选和选参仅用2024及以前或2025，但本轮属于后续探索性比较，不能作为从未触碰的独立留出测试。
- 每次训练只有数十个高度重叠窗口。当前只验证一个固定随机种子，尚未评价跨种子稳定性或统计显著性。关联系数仅反映训练期共同变化。
- predictions.csv、comparison.csv、comparison_by_series.csv保存六种方法的逐预测和指标。candidate_scores.csv及validation_predictions.csv保存候选结果，ablation.csv保存控制消融结果。
- fit_diagnostics.json包含训练边界、样本数、缩放参数和权重路径。weights/保存所有实际拟合权重，包含预测窗口和预处理信息，可用predict_checkpoint复算。manifest.json记录输入、源码、依赖和产物哈希。

## 复现

使用manifest记载的Python版本并安装requirements-monthly-lstm.lock。进入本批次code目录，以该目录src设置PYTHONPATH，运行以下命令并指定新的输出目录。

```powershell
python -X utf8 scripts/run_monthly_lstm.py --comparison-dir '{output.as_posix()}/inputs/comparison' --verify-manifest '{output.as_posix()}/manifest.json' --output '<新的输出目录>'
```
'''
    (output / 'report.md').write_text(text, encoding='utf-8')


def run(source, output, verify_manifest=None, *, workers=1):
    with training_pool(workers) as pool:
        _run(source, output, verify_manifest, workers, pool)


def _run(source, output, verify_manifest, workers, pool):
    import torch
    from herb_price_pipeline.training.monthly_lstm import select_peers, prepare_lstm_batch

    project = Path(__file__).resolve().parents[1]
    verify_loaded_source(project)
    source, output = Path(source).resolve(), Path(output).resolve()
    if output == source or output.is_relative_to(source):
        raise ValueError('output must be outside the frozen reference batch')
    source_hashes = verify_source(source)
    monthly, pairs, selected, _ = load_inputs(source / 'inputs')
    samples = prepare_samples(monthly, pairs, selected)
    common = pd.read_csv(source / 'common_samples.csv', keep_default_na=False)
    validate_common(samples, common)
    prior = pd.read_csv(source / 'predictions.csv', keep_default_na=False)
    if set(prior.model) != {'last_value', 'arima', 'xgboost'}:
        raise ValueError('reference must contain last_value, arima and xgboost')
    for _, part in prior.groupby('model'):
        validate_common(samples, part)
    evaluate_predictions(prior)
    paths = sorted((project / 'src/herb_price_pipeline').rglob('*.py'))
    paths += [Path(__file__).resolve(), project / 'scripts/run_monthly_comparison.py', project / 'pyproject.toml']
    code_hashes = {p.relative_to(project).as_posix(): file_hash(p) for p in paths}
    runtime = runtime_versions()
    metadata = dict(input_sha256=source_hashes, code_sha256=code_hashes, runtime=runtime,
                    workers=workers, candidate_grid=CANDIDATES, torch_build=torch.__version__, platform=platform.platform())
    if verify_manifest:
        previous = json.loads(Path(verify_manifest).read_text(encoding='utf-8'))
        for name, current in metadata.items():
            if previous[name] != current:
                raise ValueError(f'reproduction {name} mismatch')
    peers = select_peers(monthly, selected)
    ids = peers[peers.selected].sort_values('rank').groupby('target_series_id').peer_series_id.agg(list)
    data_by_key = prepare_lstm_batch(monthly, samples, common, ids)
    create_output(output)
    write_json(output / 'manifest.json', dict(metadata, status='running'))
    try:
        for name in source_hashes:
            target = output / 'inputs/comparison' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
        for path in paths:
            target = output / 'code' / path.relative_to(project)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        write_csv(output, 'peer_selection', peers)
        write_csv(output, 'common_samples', common)
        write_csv(output, 'sample_audit', samples)
        write_json(output / 'protocol.json', dict(metadata, peer_selection_end='2024-12',
                    test_previously_examined=True, selection_metric='validation_macro_mape_pct',
                    ablation='refit_zero_standardized_peer_channels_with_multivariate_parameters'))
        diagnostics, scores, validation_frames = [], [], []
        for model in MODELS:
            for horizon in (1, 3):
                subset = common[(common.split == 'validation') & (common.horizon_months == horizon)]
                for candidate, params in CANDIDATES.items():
                    predictions = predict_batch(data_by_key, subset, model, candidate, params, output, diagnostics, pool=pool)
                    complete = len(predictions) == len(subset)
                    score = dict(model=model, horizon_months=horizon, candidate_id=candidate,
                                 complete=complete, n=len(predictions), expected_n=len(subset), macro_mape_pct=np.nan)
                    if not predictions.empty:
                        validation_frames.append(predictions)
                    if complete:
                        summary, _ = evaluate_predictions(predictions)
                        score.update(summary.iloc[0].to_dict())
                    scores.append(score)
                    write_csv(output, 'candidate_scores', pd.DataFrame(scores))
                    print(json.dumps(dict(stage='validation', **score), ensure_ascii=False), flush=True)
        validation = pd.concat(validation_frames, ignore_index=True)
        write_csv(output, 'validation_predictions', validation)
        winners = select_candidates(pd.DataFrame(scores))
        chosen = {f'{model}_h{h}': dict(candidate_id=c, parameters=CANDIDATES[c])
                  for (model, h), c in winners.items()}
        for h in (1, 3):
            chosen[f'{ABLATION}_h{h}'] = chosen[f'lstm_multivariate_h{h}']
        write_json(output / 'selected_parameters.json', chosen)
        prediction_frames = [prior]
        for model in (*MODELS, ABLATION):
            for horizon in (1, 3):
                configuration = chosen[f'{model}_h{horizon}']
                candidate, params = configuration['candidate_id'], configuration['parameters']
                if model != ABLATION:
                    prediction_frames.append(validation[(validation.model == model)
                        & (validation.horizon_months == horizon) & (validation.candidate_id == candidate)])
                    subset = common[(common.split == 'test') & (common.horizon_months == horizon)]
                else:
                    subset = common[common.horizon_months == horizon]
                predictions = predict_batch(data_by_key, subset, model, candidate, params, output, diagnostics, pool=pool)
                if len(predictions) != len(subset):
                    raise ValueError(f'incomplete final predictions: {model}/{horizon}')
                prediction_frames.append(predictions)
                print(json.dumps(dict(stage='final', model=model, horizon=horizon, n=len(predictions))), flush=True)
        predictions = pd.concat(prediction_frames, ignore_index=True)
        summary, by_series = evaluate_predictions(predictions)
        ablation = ablation_table(summary)
        for name, frame in [('predictions', predictions), ('comparison', summary),
                            ('comparison_by_series', by_series), ('ablation', ablation)]:
            write_csv(output, name, frame)
        write_report(output, summary, ablation, chosen)
        (output / 'requirements-monthly-lstm.lock').write_text(
            '\n'.join(f'{name}=={value}' for name, value in runtime.items() if name != 'python') + '\n', encoding='utf-8')
        verify_unchanged(source, source_hashes)
        verify_unchanged(output / 'inputs/comparison', source_hashes)
        verify_unchanged(project, code_hashes)
        verify_unchanged(output / 'code', code_hashes)
        metadata.update(created_at=datetime.now(timezone.utc).isoformat(), status='complete',
                        selected_parameters=chosen, prediction_rows=len(predictions),
                        test_previously_examined=True, historical_availability='retrospective_revised_snapshot',
                        artifacts_sha256={p.relative_to(output).as_posix(): file_hash(p)
                            for p in sorted(output.rglob('*')) if p.is_file() and p != output / 'manifest.json'})
        write_json(output / 'manifest.json', metadata)
    except Exception as exc:
        write_json(output / 'manifest.json', dict(metadata, status='failed', error=f'{type(exc).__name__}: {exc}'))
        raise
    print(json.dumps(dict(output=str(output), status='complete', prediction_rows=len(predictions))), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--comparison-dir', type=Path, default=Path('data/monthly_comparison/20261110-final'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-manifest', type=Path)
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=1,
                        help='independent CPU workers, each with its own PyTorch runtime (default 1)')
    args = parser.parse_args()
    run(args.comparison_dir, args.output, args.verify_manifest, workers=args.workers)


if __name__ == '__main__':
    main()
