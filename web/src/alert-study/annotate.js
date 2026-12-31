$('title').textContent='独立盲审 · '+role+' 组'
const key='herb-review-'+meta.batch+'-'+role
let pos=0, data=new Map(), reviewer=''
try{
  const stored=JSON.parse(localStorage.getItem(key)||'null')
  if(stored){
    if(stored.batch===meta.batch && stored.role===role){
      data=checked({...stored,reviewer:'draft'},role,true)
      reviewer=stored.reviewer
      pos=cases[stored.pos]?stored.pos:0
    }
  }
}catch{note('本地保存不可用，请及时导出进度。')}
$('app').innerHTML='<section><p><b>这次变价是否值得进一步核实？</b> 请只根据当时可见的信息独立判断。关注近期区间、其他市场和报价是否可信，避免机械套用涨跌幅门槛。不要查看系统预警或与另一位复核人商量。</p>'+
  '<small>需查表示值得再核对原报价或了解情况。无需表示现有证据支持正常波动。证据不足选待定。中药材天地网原报价，重量单位未核实。请勿填写姓名和个人联系方式。</small>'+
  '<div class="row spread"><label>匿名复核人编号<input id="reviewer" autocomplete="off" maxlength="24" placeholder="2～24 位字母、数字、_ 或 -"></label><b id="progress"></b></div>'+
  '<progress id="bar" max="'+cases.length+'"></progress></section>'+
  '<section><div class="row spread"><b id="number"></b><select aria-label="跳转记录" id="jump"></select></div><div class="stack" id="case"></div>'+
  '<div class="row spread"><button id="back">上一条</button><button id="next">下一条</button><button class="primary" id="saveNext">保存并找下一条未填</button></div></section>'+
  '<section><div class="row"><button id="draft">导出进度</button><button id="finish" class="primary">导出完成的标注</button></div>'+
  '<small id="storage"></small><label>从自己的备份恢复（将替换本页草稿）<input id="restore" type="file" accept=".json"></label></section>'
$('reviewer').value=reviewer
function payload() {
  return {role,batch:meta.batch,reviewer:$('reviewer').value.trim(),pos,rows:[...data.values()]}
}
function save(){
  const row=currentRow(cases[pos].id)
  if(row.label||row.reason)data.set(row.id,row)
  const n=[...data.values()].filter(complete).length
  $('progress').textContent='已完成 '+n+' / '+cases.length
  $('bar').value=n
  $('jump').options[pos].textContent=(pos+1)+(complete(row)?'　已填':'　未填')
  try{
    localStorage.setItem(key,JSON.stringify(payload()))
    $('storage').textContent='进度保存在当前浏览器。更换电脑、浏览器或移动文件前请先导出进度。'
  }catch{$('storage').textContent='浏览器无法保存，请在关闭前导出进度。'}
}
function show(index){
  note('')
  pos=index
  const r=cases[pos]
  $('case').innerHTML=facts(r)+question(data.get(r.id))
  $('jump').innerHTML=cases.map((c,i)=>'<option value="'+i+'">'+(i+1)+(complete(data.get(c.id))?'　已填':'　未填')+'</option>').join('')
  $('jump').value=String(pos)
  $('number').textContent='第 '+(pos+1)+' 条'
  $('back').disabled=pos===0
  $('next').disabled=pos===cases.length-1
  $('case').oninput=save
  save()
}
$('reviewer').oninput=save
$('back').onclick=()=>show(pos-1)
$('next').onclick=()=>show(pos+1)
$('jump').onchange=()=>show(Number($('jump').value))
$('saveNext').onclick=()=>{
  save()
  if(!complete(data.get(cases[pos].id)))return note('请选择判断，并填写至少两个字的依据。')
  for(let i=1;i<cases.length;i++){
    const j=(i+pos)%cases.length
    if(!complete(data.get(cases[j].id)))return show(j)
  }
  note('已全部填写，请导出完成的标注。')
}
function exportRows(draft){
  save()
  try{
    const obj=payload()
    checked(obj,role,draft)
    download('变价复核-'+role+'-'+meta.batch+(draft?'-草稿':''),obj)
    note(draft?'已导出进度。':'已导出，请将 JSON 文件交给研究负责人。')
  }catch(e){note(e.message)}
}
$('draft').onclick=()=>exportRows(true)
$('finish').onclick=()=>exportRows(false)
$('restore').onchange=async e=>{
  try{
    const obj=await loadFile(e.target)
    const restored=checked(obj,role,true)
    if(data.size && !confirm('覆盖当前已填草稿？'))return
    data=restored
    $('reviewer').value=obj.reviewer
    show(cases[obj.pos]?obj.pos:0)
  }catch(e){note(e.message)}finally{e.target.value=''}
}
show(pos)
