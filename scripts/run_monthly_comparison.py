"""Compare monthly last value, ARIMA and XGBoost on a frozen common sample."""

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import shutil

import numpy as np
import pandas as pd


INPUT_FILES = ('monthly_prices.csv', 'evaluation_pairs.csv', 'selected_series.csv')
CANDIDATES = {
    'arima': {
        'arima_110': {'order': [1, 1, 0]},
        'arima_011': {'order': [0, 1, 1]},
        'arima_100': {'order': [1, 0, 0]},
    },
    'xgboost': {
        f'xgb_d{depth}_n{trees}': {'max_depth': depth, 'n_estimators': trees}
        for depth in (2, 3) for trees in (50, 100)
    },
}


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_unchanged(root, hashes):
    for name, expected in hashes.items():
        if file_hash(Path(root) / name) != expected:
            raise ValueError(f'input or code changed during run: {name}')


def load_inputs(source):
    source = Path(source)
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    for name in INPUT_FILES:
        if file_hash(source / name) != manifest['artifacts_sha256'][name]:
            raise ValueError(f'input hash mismatch: {name}')
    tables = {name.removesuffix('.csv'): pd.read_csv(source / name, keep_default_na=False)
              for name in INPUT_FILES}
    monthly = tables['monthly_prices']
    monthly['price_mean'] = pd.to_numeric(monthly.price_mean, errors='coerce')
    pairs = tables['evaluation_pairs']
    for column in ('actual', 'prediction'):
        pairs[column] = pd.to_numeric(pairs[column], errors='coerce')
    selected = tables['selected_series']
    if len(selected) != 8 or selected.series_id.nunique() != 8 or selected.herb.nunique() != 8:
        raise ValueError('expected eight distinct frozen herb series')
    return monthly, pairs, selected, manifest


def create_output(path):
    Path(path).mkdir(parents=True, exist_ok=False)


def select_candidates(candidates):
    selected = {}
    for (model, horizon), part in candidates.groupby(['model', 'horizon_months'], sort=True):
        complete = part[part.complete & np.isfinite(part.macro_mape_pct)]
        if complete.empty:
            raise ValueError(f'no candidate has complete validation coverage: {model}/{horizon}')
        winner = complete.sort_values(['macro_mape_pct', 'candidate_id']).iloc[0]
        selected[(model, int(horizon))] = winner.candidate_id
    return selected


def write_csv(output, name, frame):
    frame.to_csv(output / f'{name}.csv', index=False, encoding='utf-8-sig', float_format='%.12g')


def predict_batch(monthly, samples, subset, model, candidate_id, params, diagnostics):
    from herb_price_pipeline.training.monthly_models import KEY_COLUMNS, predict_one
    rows = []
    for sample in subset.to_dict('records'):
        diagnostic = {key: sample[key] for key in KEY_COLUMNS}
        diagnostic.update(model=model, candidate_id=candidate_id)
        try:
            result = predict_one(monthly, samples, sample, model, params)
            diagnostic.update(result, status='ok', error='')
            rows.append(dict(sample, model=model, candidate_id=candidate_id,
                             prediction=result['prediction']))
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
            diagnostic.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        diagnostics.append(diagnostic)
    return pd.DataFrame(rows)


def table(frame, columns):
    lines = ['| ' + ' | '.join(columns.values()) + ' |',
             '| ' + ' | '.join('---' for _ in columns) + ' |']
    for row in frame[list(columns)].itertuples(index=False, name=None):
        lines.append('| ' + ' | '.join(f'{v:.4f}' if isinstance(v, float) else str(v) for v in row) + ' |')
    return '\n'.join(lines)


def write_report(output, summary, by_series, candidates, selected, samples, original):
    test = summary[summary.split == 'test']
    failed = int((~candidates.complete).sum())
    text = f'''# 8味月度 ARIMA / XGBoost 同样本对比

冻结输入来自2026-11-09月度基线：川芎、泽泻、连翘、板蓝根、红花、酸枣仁、砂仁、白术，每味一条既定来源/市场/产地/规格序列。原批次截至日 {original['as_of']}，最新报价 {original['last_quote_date']}。

## 测试结果

{table(test, dict(model='模型', horizon_months='月步长', n='共同样本数', mae='MAE', rmse='RMSE', macro_mape_pct='等权MAPE%', macro_smape_pct='等权sMAPE%', direction_accuracy_pct='方向准确率%', changed_n='变价样本数', changed_mae='变价MAE', mae_improvement_pct='相对最近值MAE改善%'))}

改善率为负表示比最近值误差更大。总体MAE受价格尺度影响，应结合等权MAPE/sMAPE及逐序列结果判断；不以单个总体指标宣称模型普遍更优。

## 固定评价协议

- 复用原始月历、8味入选身份和起点/目标配对。训练初始期为2020—2024，2025用于验证选参，2026年1—10月用于最终测试。起点和目标必须在同一分区，且为每天均有记录的已结束月份。
- 共同样本资格要求含起点月的最近12个日历月完整。XGBoost使用这12个滞后，ARIMA使用截至起点的扩展历史。lag_0是起点月均，lag_11是11个月前月均。2023-01残缺月保留日历位置，所有含该月的12月窗口不用于监督学习；没有填补或把缺月跳过。
- 在起点月结束后的次月1日，预测精确第1或第3个日历月的单月均价。3月步长不表示未来3个月的平均值。
- 采用扩展历史、逐起点重新拟合。ARIMA只读取截至起点的月历，残缺月置NaN由状态空间模型处理；XGBoost只用同序列、同步长且目标月不晚于当前起点的合格历史标签。验证期及测试期已发生的观测可用于之后起点重拟合。此处的2026测试是滚动回测，不是2025年底一次发出全年预测。
- ARIMA每条序列单独拟合；XGBoost每条序列、每个步长直接预测目标价格，使用12个月滞后原价，无外部特征、全局缩放或未来信息。XGBoost固定学习率0.05、随机种子20261110、单线程和hist算法。
- 每种模型、每个步长使用一套共享参数，以2025验证集的逐序列等权MAPE最小者选定，平分按候选ID排序。候选网格在查看测试结果前固定；2026不参与选参。验证结果已经参与选择，不能当作独立效果证据。
- 候选必须覆盖所有共同验证样本才能参选；本批次有 {failed} 个候选/步长组合因预测失败失去参选资格，详情见candidate_scores.csv和model_diagnostics.csv。不收敛、非有限或非正预测均为失败；测试失败则终止批次，不静默回退或删样本。
- 三个模型严格使用相同样本键和实际值。变价样本由actual与origin_price确定；方向按actual-origin_price与prediction-origin_price的上涨/持平/下跌三分类，绝对容差1e-8。R²仅逐序列报告，恒定目标留空。最近值在共同样本上重新计算。
- 原报价重量单位仍未知，MAE/RMSE沿用原始报价数值。当前快照有 {original['revision_count']} 次修订，历史真实发布时间未核实，本轮为当前修订快照的回顾性日历回测，不能证明历史当时可取得这些数值。

## 已选参数

```json
{json.dumps(selected, ensure_ascii=False, indent=2)}
```

## 文件与后续LSTM接入

- common_samples.csv：所有模型必须覆盖的验证/测试样本、12月滞后、起点价及实际值。
- sample_audit.csv：8味全部候选样本，保留原有排除原因和新增窗口排除原因；exclusions.csv为计数。
- predictions.csv：三个已选模型的验证/测试逐条预测；comparison.csv和comparison_by_series.csv为统一指标。
- validation_predictions.csv、candidate_scores.csv、selected_parameters.json、model_diagnostics.csv：选参过程、失败与拟合时间边界。
- inputs/：本轮使用的原始冻结输入及原manifest；code/为计算源码；requirements-monthly.lock为依赖锁；manifest.json为输入、核心代码、环境和产物哈希。

后续两类LSTM应读取common_samples.csv，以相同12月窗口、序列身份、单月目标、滚动标签上界和计分函数提交预测；若修改窗口或样本资格，所有模型必须重新在共同集合评估。

使用manifest记录的Python版本，在独立环境安装依赖：`python -m pip install -r requirements-monthly.lock`（使用本批次的同名文件）。本项目为src布局，使用完整项目源码时还需在项目根目录执行 `python -m pip install -e . --no-deps`。本批次code/也保存了完整包源码与脚本，可将code/作为项目根目录安装以隔离未来代码改动。在相应项目根目录执行以下命令，输出目录必须不存在，输入参数建议使用本批次保存的inputs：

```powershell
python -X utf8 scripts/run_monthly_comparison.py --baseline-dir '{output.as_posix()}/inputs' --verify-manifest '{output.as_posix()}/manifest.json' --output data/monthly_comparison/reproduced-run
```

API依据：[statsmodels ARIMA](https://www.statsmodels.org/stable/generated/statsmodels.tsa.arima.model.ARIMA.html)、[XGBoost Python API](https://xgboost.readthedocs.io/en/stable/python/python_api.html)。具体运行版本以本批次manifest为准。
'''
    (output / 'report.md').write_text(text, encoding='utf-8')


def main():
    from herb_price_pipeline.training.monthly_models import prepare_samples, evaluate_predictions
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-dir', type=Path, default=Path('data/monthly_baseline/20261109-final'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-manifest', type=Path)
    args = parser.parse_args()
    source, output = args.baseline_dir.resolve(), args.output.resolve()
    monthly, pairs, selected_series, original = load_inputs(source)
    project = Path(__file__).resolve().parents[1]
    code_paths = sorted((project / 'src/herb_price_pipeline').rglob('*.py'))
    code_paths += [Path(__file__).resolve(), project / 'pyproject.toml']
    code_hashes = {p.relative_to(project).as_posix(): file_hash(p) for p in code_paths}
    runtime = {name: version(name) for name in ('numpy', 'pandas', 'statsmodels', 'xgboost', 'scikit-learn',
               'scipy', 'patsy', 'packaging', 'joblib', 'threadpoolctl', 'python-dateutil', 'tzdata',
               'cloudpickle', 'narwhals', 'pytz', 'six',
               'fastapi', 'pydantic', 'sqlalchemy')}
    runtime['python'] = platform.python_version()
    input_hashes = {name: file_hash(source / name) for name in (*INPUT_FILES, 'manifest.json')}
    if args.verify_manifest:
        previous = json.loads(args.verify_manifest.read_text(encoding='utf-8'))
        for key, value in (('runtime', runtime), ('code_sha256', code_hashes), ('input_sha256', input_hashes)):
            if previous[key] != value:
                raise ValueError(f'reproduction {key} mismatch')
    samples = prepare_samples(monthly, pairs, selected_series)
    common = samples[samples.eligible & samples.split.isin(['validation', 'test'])].copy()
    if common.groupby(['split', 'horizon_months']).size().to_dict() != {
        ('validation', 1): 88, ('validation', 3): 72, ('test', 1): 72, ('test', 3): 56,
    }:
        raise ValueError('frozen eight-herb common evaluation coverage changed')
    create_output(output)
    (output / 'inputs').mkdir()
    for name in (*INPUT_FILES, 'manifest.json'):
        shutil.copyfile(source / name, output / 'inputs' / name)
    verify_unchanged(output / 'inputs', input_hashes)
    write_csv(output, 'sample_audit', samples)
    write_csv(output, 'common_samples', common)
    write_csv(output, 'exclusions', samples.groupby(['split', 'horizon_months', 'eligible', 'exclusion_reason'],
              dropna=False).size().rename('n').reset_index())
    diagnostics, scores, validation_frames = [], [], []
    for model, configurations in CANDIDATES.items():
        for horizon in (1, 3):
            subset = common[(common.split == 'validation') & (common.horizon_months == horizon)]
            for candidate_id, params in configurations.items():
                predictions = predict_batch(monthly, samples, subset, model, candidate_id, params, diagnostics)
                complete = len(predictions) == len(subset)
                result = dict(model=model, horizon_months=horizon, candidate_id=candidate_id,
                              complete=complete, expected_n=len(subset), n=len(predictions), macro_mape_pct=np.nan)
                if not predictions.empty:
                    validation_frames.append(predictions)
                if complete:
                    summary, _ = evaluate_predictions(predictions)
                    result.update(summary.iloc[0].to_dict())
                scores.append(result)
                print(json.dumps(dict(stage='validation', **result), ensure_ascii=False), flush=True)
    candidate_scores = pd.DataFrame(scores)
    write_csv(output, 'candidate_scores', candidate_scores)
    write_csv(output, 'model_diagnostics', pd.DataFrame(diagnostics))
    validation = pd.concat(validation_frames, ignore_index=True) if validation_frames else pd.DataFrame()
    write_csv(output, 'validation_predictions', validation)
    winners = select_candidates(candidate_scores)
    chosen = {f'{model}_h{h}': dict(candidate_id=c, parameters=CANDIDATES[model][c])
              for (model, h), c in winners.items()}
    (output / 'selected_parameters.json').write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding='utf-8')
    baseline = common.copy()
    baseline['model'], baseline['candidate_id'] = 'last_value', 'last_value'
    baseline['prediction'] = baseline.origin_price
    prediction_frames = [baseline]
    for (model, horizon), candidate_id in winners.items():
        prediction_frames.append(validation[(validation.model == model) & (validation.horizon_months == horizon)
                                            & (validation.candidate_id == candidate_id)])
        subset = common[(common.split == 'test') & (common.horizon_months == horizon)]
        predictions = predict_batch(monthly, samples, subset, model, candidate_id,
                                    CANDIDATES[model][candidate_id], diagnostics)
        write_csv(output, 'model_diagnostics', pd.DataFrame(diagnostics))
        if len(predictions) != len(subset):
            raise ValueError(f'test predictions failed; batch incomplete: {model}/{horizon}; see model_diagnostics.csv')
        prediction_frames.append(predictions)
        print(json.dumps(dict(stage='test', model=model, horizon=horizon, n=len(predictions))), flush=True)
    predictions = pd.concat(prediction_frames, ignore_index=True)
    summary, by_series = evaluate_predictions(predictions)
    for name, frame in [('predictions', predictions), ('comparison', summary), ('comparison_by_series', by_series)]:
        write_csv(output, name, frame)
    write_report(output, summary, by_series, candidate_scores, chosen, samples, original)
    for path in code_paths:
        target = output / 'code' / path.relative_to(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    verify_unchanged(project, code_hashes)
    verify_unchanged(output / 'code', code_hashes)
    verify_unchanged(output / 'inputs', input_hashes)
    (output / 'requirements-monthly.lock').write_text(
        '\n'.join(f'{k}=={v}' for k, v in runtime.items() if k != 'python') + '\n', encoding='utf-8')
    metadata = dict(created_at=datetime.now(timezone.utc).isoformat(), status='complete',
                    baseline_directory=str(source), input_sha256=input_hashes, code_sha256=code_hashes,
                    runtime=runtime, candidate_grid=CANDIDATES, selected_parameters=chosen,
                    horizons_months=[1, 3], window_months=12, initial_train_end='2024-12',
                    validation_end='2025-12', protocol='expanding_refit_labels_available_through_origin',
                    selection_metric='validation_macro_mape_pct', test_used_for_selection=False,
                    historical_availability=original['historical_availability'],
                    artifacts_sha256={p.relative_to(output).as_posix(): file_hash(p)
                                      for p in sorted(output.rglob('*')) if p.is_file()})
    (output / 'manifest.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(output=str(output), prediction_rows=len(predictions), status='complete'), ensure_ascii=False))


if __name__ == '__main__':
    main()
