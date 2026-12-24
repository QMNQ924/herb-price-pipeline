"""Independently audit a frozen mining batch using SQL and direct formulas.

This verifier does not import the project's aggregation or mining functions.
"""
import argparse
import calendar
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from itertools import combinations
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd


def audit(batch, output):
    bundle = json.loads((batch / 'analysis.json').read_text(encoding='utf-8'))
    model = json.loads((batch / 'model.json').read_text(encoding='utf-8'))
    manifest = json.loads((batch / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['status'] == 'complete'
    for name, expected in manifest['artifacts_sha256'].items():
        path = (batch / name).resolve()
        assert path.is_relative_to(batch.resolve())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, name
    selected = pd.read_csv(batch / 'selected_series.csv', keep_default_na=False)
    monthly = pd.read_csv(batch / 'monthly_prices.csv', float_precision='round_trip')
    returns = pd.read_csv(batch / 'returns.csv', float_precision='round_trip')
    groups = defaultdict(list)
    with sqlite3.connect((batch / 'source.sqlite3').resolve().as_uri() + '?mode=ro', uri=True) as db:
        mapping = {int(row.api_series_id): row.series_id for row in selected.itertuples()}
        for api_id, day, price in db.execute('SELECT series_id, quote_date, source_price FROM price_observation WHERE quote_date BETWEEN ? AND ?', ('2020-01-01', manifest['as_of'])):
            if api_id in mapping:
                groups[(mapping[api_id], day[:7])].append(Decimal(str(price)))
    monthly_index = monthly.set_index(['series_id', 'month'])
    expected_means = {}
    expected_complete = {}
    max_mean_difference = 0.0
    for key, row in monthly_index.iterrows():
        values = groups[key]
        complete = len(values) == calendar.monthrange(*map(int, key[1].split('-')))[1] and key[1] < manifest['as_of'][:7]
        assert int(row.observed_days) == len(values), key
        assert bool(row.complete_month) == complete, key
        expected_complete[key] = complete
        if values:
            value = sum(values) / len(values)
            expected_means[key] = value
            difference = abs(float(value) - row.price_mean)
            max_mean_difference = max(max_mean_difference, difference)
            assert difference < 1e-9, key
        else:
            assert pd.isna(row.price_mean), key
    expected_returns = {}
    max_return_difference = 0.0
    for row in returns.itertuples():
        key = (row.series_id, row.month)
        previous = (row.series_id, str(pd.Period(row.month, freq='M')-1))
        eligible = expected_complete.get(key, False) and expected_complete.get(previous, False)
        assert bool(row.eligible) == eligible, key
        if eligible:
            value = 100*(expected_means[key]-expected_means[previous])/expected_means[previous]
            expected_returns[key] = float(value)
            difference = abs(float(value)-row.return_pct)
            max_return_difference = max(max_return_difference,difference)
            assert difference < 1e-9, key
        else:
            assert pd.isna(row.return_pct), key
    coverage = bundle['coverage']
    ids = sorted(row['series_id'] for row in coverage if row['included'])
    assert ids == sorted(row['series_id'] for row in coverage if sum(s == row['series_id'] and m <= '2024-12' for s,m in expected_returns) >= 48)
    matrices = {}
    for period in ('discovery', 'later'):
        period_data = bundle[f'{period}_period']
        sets = [{month for series,month in expected_returns if series == identifier and period_data['start'] <= month <= period_data['end']} for identifier in ids]
        common = sorted(set.intersection(*sets)) if sets else []
        assert period_data['common_months'] == common
        matrices[period] = np.array([[expected_returns[(identifier,month)] for identifier in ids] for month in common],dtype=float).reshape(len(common),len(ids))
    association = bundle['method']['association']
    tolerance = association.get('threshold_tolerance_pct', 0.0)
    threshold = association['change_threshold_pct']
    feature_names = ['mean_return_pct', 'volatility_pct', 'large_change_fraction']
    features = {}
    for period, matrix in matrices.items():
        features[period] = np.column_stack([matrix.mean(axis=0),matrix.std(axis=0,ddof=0), (np.abs(matrix) >= threshold-tolerance).mean(axis=0)]) if len(matrix) else None
    clusters = bundle['clusters']
    feature_difference = 0.0
    if clusters['status'] == 'ready':
        members = {member['series_id']: member for member in clusters['members']}
        for period in ('discovery','later'):
            for index, identifier in enumerate(ids):
                if members[identifier][period] is not None:
                    for feature_index,name in enumerate(feature_names):
                        difference = abs(members[identifier][period][name]-features[period][index,feature_index])
                        feature_difference = max(feature_difference,difference)
                        assert difference < 1e-9,(identifier,period,name)
        means = features['discovery'].mean(axis=0)
        scales = features['discovery'].std(axis=0,ddof=0)
        scales[scales == 0] = 1
        np.testing.assert_allclose(model['scaler']['mean'],means,atol=1e-9,rtol=1e-12)
        np.testing.assert_allclose(model['scaler']['scale'],scales,atol=1e-9,rtol=1e-12)
        centers = np.array(model['centers'])
        labels = {}
        for period in ('discovery','later'):
            if features[period] is None or (period=='later' and len(matrices[period])<12):
                continue
            scaled = (features[period]-means)/scales
            labels[period] = np.linalg.norm(scaled[:,None,:]-centers[None,:,:],axis=2).argmin(axis=1)+1
            key = 'cluster' if period=='discovery' else 'later_cluster'
            assert labels[period].tolist() == [members[s][key] for s in ids]
        scaled=(features['discovery']-means)/scales
        distances=np.linalg.norm(scaled[:,None,:]-scaled[None,:,:],axis=2)
        silhouettes=[]
        for index,cluster in enumerate(labels['discovery']):
            own = labels['discovery']==cluster
            a=distances[index,own].sum()/(own.sum()-1)
            b=min(distances[index,labels['discovery']==other].mean() for other in set(labels['discovery']) if other != cluster)
            silhouettes.append((b-a)/max(a,b) if max(a,b) else 0)
        assert abs(np.mean(silhouettes)-clusters['silhouette'])<1e-9
        valid=[candidate for candidate in clusters['candidates'] if candidate['status']=='valid']
        best=sorted(valid,key=lambda row:(-row['silhouette'],row['k']))[0]
        assert best['k']==clusters['selected_k']
        if 'later' in labels:
            assert abs(np.mean(labels['discovery']==labels['later'])-clusters['stability_fraction'])<1e-9
    transactions={}
    for period,matrix in matrices.items():
        transactions[period]={(identifier,direction):matrix[:,index] >= threshold-tolerance if direction=='up' else matrix[:,index] <= -threshold+tolerance
                              for index,identifier in enumerate(ids) for direction in ('up','down')}
    def metrics(period,a,b):
        left,right=transactions[period][a],transactions[period][b]
        n,na,nb,nab=len(left),int(left.sum()),int(right.sum()),int((left&right).sum())
        confidence=nab/na if na else None
        return dict(n=n,antecedent_n=na,consequent_n=nb,joint_n=nab,support=nab/n if n else None,
                    confidence=confidence,lift=confidence/(nb/n) if na and nb and n else None)
    def eligible(row):
        return row['support'] is not None and row['support']>=.1 and row['confidence'] is not None and row['confidence']>=.6 and row['lift'] is not None and row['lift']>=1.2
    expected_rules={}
    for a,b in combinations(transactions['discovery'],2):
        if a[0]==b[0]:continue
        for left,right in ((a,b),(b,a)):
            result=metrics('discovery',left,right)
            if eligible(result):expected_rules[(left,right)]=result
    actual_rules={((row['antecedent']['series_id'],row['antecedent']['direction']),(row['consequent']['series_id'],row['consequent']['direction'])):row for row in bundle['rules']}
    assert actual_rules.keys()==expected_rules.keys(), 'selected rule keys differ'
    for (a,b), row in actual_rules.items():
        for period in ('discovery','later'):
            expected=metrics(period,a,b)
            for name,value in expected.items():
                if value is None:assert row[period][name] is None
                else:assert abs(value-row[period][name])<1e-9
        assert row['later_meets_thresholds']==eligible(metrics('later',a,b))
    for row in bundle['correlations']:
        for period in ('discovery','later'):
            matrix=matrices[period]
            a,b=matrix[:,ids.index(row['left_series_id'])],matrix[:,ids.index(row['right_series_id'])]
            expected=float(np.corrcoef(a,b)[0,1]) if len(a)>=2 and a.std()>1e-12 and b.std()>1e-12 else None
            assert row[f'{period}_n']==len(a)
            actual=row[f'{period}_r']
            if expected is None:assert actual is None
            else:assert abs(expected-actual)<1e-9
    report={'status':'pass','verified_at':datetime.now(timezone.utc).isoformat(),'batch':str(batch.resolve()),
            'verifier_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'source_manifest_sha256':hashlib.sha256((batch/'manifest.json').read_bytes()).hexdigest(),
            'artifact_hashes_verified':len(manifest['artifacts_sha256']),'monthly_cells':len(monthly),
            'return_cells':len(returns),'included_series':len(ids),'common_months':{k:len(v) for k,v in matrices.items()},
            'rules_verified':len(actual_rules),'correlations_verified':len(bundle['correlations']),
            'max_monthly_difference':max_mean_difference,'max_return_difference':max_return_difference,
            'max_feature_difference':feature_difference,
            'scope':'Independent SQL aggregation, direct Decimal return formulas, exhaustive pair counting, scaler/nearest-centre/silhouette checks; no project analysis functions.'}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    audit(args.batch,args.output)
