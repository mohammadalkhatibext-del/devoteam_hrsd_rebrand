import { chromium } from 'playwright'
const BASE = 'http://localhost:5179'
const docs = {
  private: [
    { document_id:'d1', filename:'Remote-Work-Policy-2026.pdf', scope:'private', can_delete:true },
    { document_id:'d2', filename:'Internal-HR-Circular-114.docx', scope:'private', can_delete:true },
  ],
  minister: [ { document_id:'d3', filename:'Ministerial-Decree-88.pdf', scope:'minister', can_delete:false, uploaded_by_name:'A. Al-Otaibi' } ],
  public: [ { document_id:'d4', filename:'Labor-Law-Guide.pdf', scope:'public', can_delete:false } ],
}
const browser = await chromium.launch()
async function run(path, lang, file, sidebarPinned='0') {
  const ctx = await browser.newContext({ viewport:{width:1440,height:900} })
  await ctx.addInitScript(([l,p])=>{
    localStorage.setItem('hrsd_auth_token','t')
    localStorage.setItem('hrsd_auth_user', JSON.stringify({username:'Omar Malkawi', role:'user'}))
    localStorage.setItem('hrsd_sidebar_pinned', p)
    localStorage.setItem('hrsd_language', l)
    localStorage.removeItem('consultSourcesCollapsed')
  }, [lang, sidebarPinned])
  await ctx.route('**/api/**', r=>r.fulfill({status:200,contentType:'application/json',body:'[]'}))
  await ctx.route('**/rag-assistant/my-documents', r=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(docs)}))
  const page = await ctx.newPage()
  await page.goto(`${BASE}${path}`,{waitUntil:'domcontentloaded'})
  await page.waitForTimeout(1700)
  await page.screenshot({path:file})
  console.log('shot', file)
  await ctx.close()
}
await run('/consultation-agent','en','.shot-cons-ltr.png')
await run('/consultation-agent','ar','.shot-cons-rtl.png')
await run('/consultation-agent','en','.shot-cons-open.png','1')
await run('/assistant','en','.shot-assistant.png')
await browser.close()
console.log('done')
