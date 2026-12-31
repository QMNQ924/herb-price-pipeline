// Run the shipped pages on disposable in-memory records; no downloads are persisted.
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'

function open(name) {
  const html=readFileSync(new URL('../src/alert-study/published/'+name+'.html', import.meta.url),'utf8')
  const dom=new JSDOM(html,{runScripts:'outside-only',url:'https://example.invalid/'+name})
  const w=dom.window
  const source=w.document.querySelector('script:not([type])').textContent
  const payload=JSON.parse(w.document.getElementById('payload').textContent)
  w.eval(source+'\nwindow.qa={checked,complete,'+(payload.role==='organizer'?'score,combine':'show,payload')+'}')
  return {dom,w,qa:w.qa,payload,get:id=>w.document.getElementById(id)}
}

const a=open('01_独立盲审A'), b=open('02_独立盲审B'), org=open('03_评价与争议复核')
try{
  const ids=page=>page.payload.cases.map(r=>r.id)
  assert.notDeepEqual(ids(a),ids(b))
  assert.deepEqual(ids(a).sort(),ids(b).sort())
  for(const page of [a,b]){
    assert.deepEqual(Object.keys(page.payload.meta).sort(),['batch','end','start'])
    for(const row of page.payload.cases){
      assert.deepEqual(Object.keys(row).sort(),['change','day','herb','history','id','market','origin','peers','previous','price','specification'])
      assert.equal(row.history.length,30)
      assert.equal(row.history.at(-1),row.previous)
    }
    page.get('reason').value='test-only'
    page.get('reason').dispatchEvent(new page.w.Event('input',{bubbles:true}))
    assert.equal(page.qa.payload().rows[0].reason,'test-only')
    page.w.document.querySelector('[value="需查"]').click()
    page.get('saveNext').click()
    assert.equal(page.get('number').textContent,'第 2 条')
    page.get('back').click()
    assert.equal(page.get('reason').value,'test-only')
    page.get('finish').click()
    assert.ok(page.get('message').textContent)
  }
  const {meta,cases}=org.payload
  assert.equal(meta.changes,cases.length)
  const score=org.qa.score
  for(const method of ['persistent','retention']){
    const pairs=cases.filter(r=>r.after!=null).map(r=>({hit:r.hit,label:(method==='persistent'?r.persistent:r.state==='retained')?'需查':'无需'}))
    assert.deepEqual(JSON.parse(JSON.stringify(score(pairs))),meta[method])
  }
  assert.equal(score([]).f1,null)
  assert.equal(score([{label:'待定',hit:true}]).n,0)
  const trial=(role,reviewer)=>({role,reviewer,batch:meta.batch,rows:cases.map((r,i)=>({id:r.id,label:i%2?'需查':'无需',reason:'test-only'}))})
  const first=trial('A','qa01'), second=trial('B','qa02')
  const combine=org.qa.combine
  assert.throws(()=>combine(first,{...second,batch:'other'}))
  assert.throws(()=>combine(first,{...second,reviewer:'QA01'}))
  assert.throws(()=>combine(first,{...second,rows:second.rows.slice(1)}))
  assert.throws(()=>combine(first,{...second,rows:[...second.rows,second.rows[0]]}))
  combine(first,second)
  assert.ok(org.get('result').textContent.includes('变价日全量'))
  second.rows[0].label='需查'
  combine(first,second)
  assert.equal(org.get('objective').style.display,'none')
  org.get('judge').value='qa01'
  org.get('apply').click()
  assert.ok(org.get('message').textContent.includes('第三人'))
  org.get('judge').value='qa03'
  org.w.document.querySelector('[value="待定"]').click()
  org.get('reason').value='<img src=x>'
  org.get('reason').dispatchEvent(new org.w.Event('input',{bubbles:true}))
  org.get('apply').click()
  assert.ok(org.get('result').textContent.includes('排除待定 1 条'))
  assert.equal(org.get('result').querySelector('img'),null)
  console.log('PASS: blind packets, progress, two objective tables, invalid imports, adjudication, pending exclusion')
}finally{
  for(const page of [a,b,org])page.dom.window.close()
}
