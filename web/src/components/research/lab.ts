export type Group = 'core' | 'transfer'
export type Gate = 'both' | 'daily' | 'balanced'
export interface Forecast {
  target:string; h:number; model:Gate; score:number; price:number; actual:number|null
}
export interface Series {
  code:string; herb:string; specification:string; origin:string; market:string; group:Group
  series_id:number; herb_id:number; forecasts:Forecast[]; history:{month:string;price:number}[]
}
export interface IndustryPoint { as_of:string; published:string; value:number; url:string }
export interface Comparison {
  group:Group; period:'replay'|'november'|'matched'|'fixed'|'fixed_matched'; h:number; model:string; n:number
  mape:number; rmse:number; mae:number; da:number; r2:number|null
  tp:number|null; tn:number|null; fp:number|null; fn:number|null
}
export interface Lab {
  month:string; issued:string; series:Series[]; industry:IndustryPoint[]; comparison:Comparison[]
  factors:{group:string; train:number; test:number; base_mae_pp:number; delta_mae_pp:number; min_delta:number; max_delta:number}[]
  context:{setting:string; features:number; mae_pp:number; rmse_pp:number; first_test_origin:string; last_test_origin:string; test_n:number}[]
  coverage:{weather:number; policy:number; area:number; total:number}
}
export const gates = {both:'日价 + 类别平衡',daily:'仅加日价',balanced:'仅加类别平衡'}
export const groups = {core:'核心 8 味',transfer:'留出 20 味'}
export const signed = (n:number,digits=2) => (n>0?'+':'') + n.toFixed(digits)
export const pct = (value:number,base:number) => signed((value/base-1)*100)+'%'
