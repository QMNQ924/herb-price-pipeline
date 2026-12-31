const $ = id => document.getElementById(id)
const {cases,meta,role} = JSON.parse($('payload').textContent)
const escapeText = value => String(value).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')
const pct = n => n==null?'—':(n*100).toFixed(2)+'%'
const choices=['需查','无需','待定']
const note = message => { $('message').textContent=message }
const reviewerOK = id => typeof id==='string' && /^[A-Za-z0-9_-]{2,24}$/.test(id)
const complete = row => !!row && choices.includes(row.label) && typeof row.reason==='string' &&
  row.reason.trim().length>=2 && row.reason.length<=400
$('meta').textContent=meta.start+' 至 '+meta.end+'　·　'+cases.length+' 次变价　·　批次 '+meta.batch
function download(name, obj) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)],{type:'application/json'}))
  const a=document.createElement('a')
  a.href=url
  a.download=name+'.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
function checked(obj, expected, allowDraft=false) {
  if(obj.batch!==meta.batch || obj.role!==expected || !reviewerOK(obj.reviewer) || !Array.isArray(obj.rows))
    throw Error('批次、角色或复核人编号不匹配')
  const valid=new Set(cases.map(r=>r.id))
  const found=new Map()
  for(const row of obj.rows){
    if(!valid.has(row.id)||found.has(row.id)||!(choices.includes(row.label)||(allowDraft&&row.label===''))||
      typeof row.reason!=='string'||row.reason.length>400||(!allowDraft&&!complete(row)))
      throw Error('记录重复、编号无效、判断或理由不完整')
    found.set(row.id,row)
  }
  if(!allowDraft && found.size!==cases.length) throw Error('须先完成全部变价记录，证据不足可以选择待定')
  return found
}
async function loadFile(input) {
  const f=input.files[0]
  if(!f||f.size>2000000) throw Error('请选择本批次导出的 JSON 文件')
  return JSON.parse(await f.text())
}
function facts(r) {
  const values=r.history.filter(n=>n!=null)
  const range=values.length?Math.min(...values)+' ～ '+Math.max(...values)+' 元':'无记录'
  return '<div class="row spread"><h2>'+escapeText([r.herb,r.market,r.origin,r.specification].join(' · '))+'</h2><b>'+escapeText(r.day)+'</b></div>'+
    '<div class="row"><span class="font">'+r.previous+' → '+r.price+' 元</span><b>'+ (r.change>0?'+':'')+r.change.toFixed(2)+'%</b></div>'+
    '<p>此前 30 天　'+range+'（'+values.length+' 天有报价）</p>'+
    '<p>同日其他市场的同产地、同规格报价　'+(r.peers.map(p=>escapeText(p.market)+' '+p.previous+' → '+p.price).join('，')||'无可比记录')+'</p>'+
    '<details><summary>前 30 天逐日报价</summary><p>'+r.history.map((v,i)=>'前'+(30-i)+'天 '+(v??'缺报')).join('　')+'</p></details>'
}
function question(row) {
  return '<div class="choice">'+choices.map(v=>'<label><input name="label" type="radio" value="'+v+'" '+(row?.label===v?'checked':'')+'>'+v+'</label>').join('')+'</div>'+
    '<label>判断依据（必填）<textarea id="reason" maxlength="400" rows="2" placeholder="写明支持判断的报价或疑点。证据不足时说明缺少什么。">'+escapeText(row?.reason||'')+'</textarea></label>'
}
function currentRow(id) {
  return {id,label:document.querySelector('input[name=label]:checked')?.value||'',reason:$('reason').value.trim()}
}
