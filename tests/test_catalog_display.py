"""Regression tests for the public event/bottle catalog and date filters."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node.js is needed to test the browser script')
class CatalogDisplayTests(unittest.TestCase):
    def test_categories_dates_and_default_archive_filter(self):
        js = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(process.argv[1], 'utf8');
let script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(script);
script = script.slice(0, script.indexOf("fetch('./events.json')"));
script = script.replace(/const tokyoToday=.*?;\n/, "const tokyoToday=()=>'2026-12-05';\n")
               .replace(/const tokyoClock=.*?;\n/, "const tokyoClock=()=>'15:14';\n");
const record = (id, title, category, dateLabel, date, addedAt='2026-11-30') => ({
  id: 'WEJ-2026-'+id, title, category, dateLabel, date, addedAt,
  region:'東京都',venue:'公式で確認',price:'公式で確認',url:'https://example.com',publicDescription:'公式情報'
});
const records = [
  record('252','August bottle','限定ボトル（トリプルカスク）','2026/8月下旬（具体日未公表）','2026-08-01'),
  record('240','Old undated bottle','外商限定販路・数量限定','発売日未確認','2026-11-30'),
  record('002','Past festival','フェス','2026/11/06-11/07','2026-11-06'),
  record('060','Past festival legacy category','限定販売','2026/11/29','2026-11-29'),
  record('134','Multiple tasting sessions','蒸溜所試飲販売','2026/11/29・12/05〜12/06','2026-11-29'),
  record('112','Ongoing event','バー','2026/08/21-2027/01/31','2026-08-21'),
  record('028','Future festival','フェス','2027/01/11','2027-01-11'),
  record('144','Separated days','蒸溜所体験・限定宿泊／オリジナルボトル','2026/12/12・2027/03/13','2026-12-12'),
  record('316','Expired draw','限定販売・抽選','2026/12/03 12:00〜2026/12/05 11:59','2026-12-03'),
  record('306','Deadline only','抽選販売・限定品','開始日未公表／2026/12/08締切','2026-12-03'),
  record('310','Upcoming sale','数量限定販売・限定ボトル','2026/12/18〜2027/01/03','2026-12-18'),
  record('318','Undated fresh bottle','限定シングルカスク・日本市場限定','正式発売日未確認','2026-12-05','2026-12-05')
];
const elements={q:{value:''},region:{value:''},category:{value:''},sort:{value:'date'},hideEnded:{checked:true},sortNote:{},count:{},cards:{}};
const ctx=vm.createContext({document:{getElementById:id=>elements[id]},records});
vm.runInContext(script+'\nall=records;globalThis.api={catalogKind,catalogTiming,status};render()',ctx);
const api=ctx.api, by=id=>records.find(e=>e.id.endsWith('-'+id));
assert.equal(api.catalogKind(by('252')),'bottles');
assert.equal(api.catalogKind(by('060')),'events');
for(const category of ['ホテルバー・期間限定フェア','酒販店・期間限定有料試飲企画','ホテルバー・飲み比べ企画','試飲・ポップアップ','個人酒販店・店頭試飲','カルチャー教室・勉強会・試飲','バー・ホテル共同企画／ペアリング・新商品お披露目','試飲・ペアリング','蒸溜所・無料入場・先着予約'])assert.equal(api.catalogKind({category}),'events',category);
for(const category of ['限定企画・ウイスキーくじ','限定数量ランダム販売','新商品・海外ボトラーズ（単一樽未確認）'])assert.equal(api.catalogKind({category}),'bottles',category);
assert.equal(api.catalogTiming(by('134'),'2026-12-05').matchesDay('2026-12-04'),false);
assert.equal(api.catalogTiming(by('144'),'2027-02-01').key,'2027-03');
assert.equal(api.catalogTiming(by('316'),'2026-12-05','bottles','15:14').active,false);
assert.equal(api.catalogTiming(by('306'),'2026-12-05').active,true);
for(const title of ['August bottle','Old undated bottle','Past festival','Deadline only'])assert(!elements.cards.innerHTML.includes(title),title);
assert(elements.cards.innerHTML.includes('Ongoing event'));
assert(elements.cards.innerHTML.includes('Future festival'));
assert(!elements.cards.innerHTML.includes('2026年8月'));
assert(!elements.cards.innerHTML.includes('2026年11月'));
vm.runInContext("activeView='bottles';render()",ctx);
for(const title of ['August bottle','Old undated bottle','Expired draw','Future festival'])assert(!elements.cards.innerHTML.includes(title),title);
for(const title of ['Deadline only','Upcoming sale','Undated fresh bottle'])assert(elements.cards.innerHTML.includes(title),title);
assert(elements.cards.innerHTML.includes('日付・販売状況未確認'));
elements.hideEnded.checked=false;
vm.runInContext('render()',ctx);
assert(elements.cards.innerHTML.includes('過去の情報・期間終了（記録）'));
assert(elements.cards.innerHTML.includes('August bottle'));
assert(elements.cards.innerHTML.includes('Old undated bottle'));
assert(!elements.cards.innerHTML.includes('Past festival'));
"""
        result = subprocess.run(
            ['node', '-e', js, str(ROOT / 'index.html')],
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
