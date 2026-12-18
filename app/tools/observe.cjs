// Read the visible Seoul public map in a fresh, unsigned browser context.
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

function installedBrowser() {
  try { return require("playwright").chromium; } catch {}
  const base = path.join(os.homedir(), "AppData", "Local", "Programs", "Python");
  const candidates = [path.resolve(__dirname,"../.venv/Lib/site-packages/playwright/driver/package")];
  if (fs.existsSync(base)) {
    for (const dir of fs.readdirSync(base).filter(d => /^Python[0-9]+$/.test(d))) {
      candidates.push(path.join(base,dir,"Lib/site-packages/playwright/driver/package"));
    }
  }
  const found = candidates.find(p => fs.existsSync(path.join(p,"index.js")));
  if (!found) throw new Error("NO_BROWSER");
  return require(found).chromium;
}

const url = "https://data.seoul.go.kr/SeoulRtd/map?hotspotNm=" + encodeURIComponent("성수카페거리");
// Use the public map's population clock, never the browser's fetch time.
// The hour is printed without a leading zero after midnight.
function publicTimes(stamp,time) {
  const day=stamp.trim().match(/^(\d{4}-\d\d-\d\d)\s+((?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d)\s*기준$/);
  const shown=time.trim().match(/^\*?\s*([01]?\d|2[0-3]):([0-5]\d)\s*기준$/);
  if (!day || !shown) throw new Error("UNCONFIRMED");
  const utc=Date.parse(day[1]+"T00:00:00Z");
  if (!Number.isFinite(utc) || new Date(utc).toISOString().slice(0,10)!==day[1]) throw new Error("UNCONFIRMED");
  const hour=shown[1].padStart(2,"0");
  let date=day[1];
  if (day[2].startsWith("00") && hour==="23") {
    date=new Date(utc-86400000).toISOString().slice(0,10);
  }
  return {ppltn_time:date+" "+hour+":"+shown[2], retrieved_at:day[1]+" "+day[2]};
}

async function readPublicMap() {
  const browser = await installedBrowser().launch({ headless:true, timeout:8000 });
  try {
    const page = await browser.newPage({locale:"ko-KR",timezoneId:"Asia/Seoul",viewport:{width:1920,height:1080}});
    page.setDefaultTimeout(10000);
    await page.goto(url,{waitUntil:"domcontentloaded",timeout:12000});
    if (new URL(page.url()).origin !== "https://data.seoul.go.kr") throw new Error("WRONG_SOURCE");
    const notice = page.locator(".map-notice-popup__backdrop:visible").first();
    if (await notice.count()) await notice.click({position:{x:12,y:12},timeout:1800}).catch(()=>{});
    await page.waitForFunction(() => {
      const visible = s => [...document.querySelectorAll(s)].find(e=>e.offsetWidth && e.innerText.trim())?.innerText.trim();
      return visible(".rpt_hotspotNm")==="성수카페거리" && /^\d[\d,]*\s*~\s*\d[\d,]*$/.test(visible(".real_pop_num")||"")
        && /기준/.test(visible(".home_standard_time")||"") && /기준/.test(visible(".rpt_date")||"");
    });
    await page.locator(".cmrcl-text-home:visible").first().waitFor({timeout:2200}).catch(()=>{});
    const fields = await page.evaluate(() => {
      const text = s => [...document.querySelectorAll(s)].find(e=>e.offsetWidth && e.innerText.trim())?.innerText.trim() || "";
      return { place:text(".rpt_hotspotNm"), stamp:text(".rpt_date"), time:text(".home_standard_time"),
        level:text(".pop_congest"), population:text(".real_pop_num"), commercial:text(".cmrcl-text-home") };
    });
    const times = publicTimes(fields.stamp, fields.time);
    const range = fields.population.replaceAll(",","").split("~").map(Number);
    if (fields.place!=="성수카페거리" ||
        !["여유","보통","약간 붐빔","붐빔"].includes(fields.level) ||
        !range.every(Number.isSafeInteger) || range[0]>range[1]) throw new Error("UNCONFIRMED");
    const commercial=["한산한","한가한","보통","바쁜","분주한"].find(v=>fields.commercial.startsWith(v)) || null;
    return {source:"PUBLIC_WEB",url,area_nm:fields.place,area_cd:"POI068",
      code_basis:"OA-21778 장소 목록의 정확한 명칭과 대조",...times,
      congest_lvl:fields.level,pop_min:range[0],pop_max:range[1],
      commercial,commercial_time:null};
  } finally {
    await browser.close();
  }
}
module.exports = {publicTimes};
if (require.main === module) readPublicMap().then(row=>console.log(JSON.stringify(row))).catch(e=>{
  console.error(e.message==="NO_BROWSER"?"NO_BROWSER":"PUBLIC_MAP_UNAVAILABLE");
  process.exitCode=1;
});
