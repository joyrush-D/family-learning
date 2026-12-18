// 本地构建校验：在没有微信开发者工具的机器上，先把能静态查出来的问题全部查掉。
// 运行：node wechat/tools/check_miniprogram.js
//
// 检查项：
//   1. 所有 .json 配置可被解析（app.json / 页面 json / project.config.json / sitemap.json）
//   2. 所有 .js 语法可被解析（只做语法检查，不执行，避免 wx.* 未定义）
//   3. app.json 里声明的每个页面，四个文件（js/json/wxml/wxss）都存在
//   4. 磁盘上的页面文件都被 app.json 声明，避免留下孤儿页面
//   5. 发布前必须替换的占位符（AppID、业务域名）
//   6. web-view 只加载配置里的域名，不出现硬编码地址
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MP = path.join(ROOT, 'miniprogram');

const problems = [];
const notes = [];
const checked = { json: 0, js: 0, wxml: 0, wxss: 0 };

function fail(message) { problems.push(message); }
function note(message) { notes.push(message); }

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

// ---- 1. JSON ----
const jsonFiles = walk(MP).filter((f) => f.endsWith('.json'));
for (const file of jsonFiles) {
  checked.json += 1;
  try {
    JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (err) {
    fail('JSON 无法解析：' + path.relative(ROOT, file) + ' → ' + err.message);
  }
}

// ---- 2. JS 语法 ----
const jsFiles = walk(MP).filter((f) => f.endsWith('.js'));
for (const file of jsFiles) {
  checked.js += 1;
  try {
    new vm.Script(fs.readFileSync(file, 'utf8'), { filename: file });
  } catch (err) {
    fail('JS 语法错误：' + path.relative(ROOT, file) + ' → ' + err.message);
  }
}

// ---- 3/4. 页面与声明一致 ----
const appJsonPath = path.join(MP, 'app.json');
let appJson = null;
try {
  appJson = JSON.parse(fs.readFileSync(appJsonPath, 'utf8'));
} catch (err) {
  fail('app.json 无法解析：' + err.message);
}

if (appJson) {
  const declared = Array.isArray(appJson.pages) ? appJson.pages : [];
  if (!declared.length) fail('app.json 没有声明任何页面');

  for (const page of declared) {
    for (const ext of ['js', 'json', 'wxml', 'wxss']) {
      const file = path.join(MP, page + '.' + ext);
      if (!fs.existsSync(file)) {
        fail('页面缺少文件：' + page + '.' + ext);
      } else if (ext === 'wxml') checked.wxml += 1;
      else if (ext === 'wxss') checked.wxss += 1;
    }
  }

  // app.json 的第一项是启动页，必须是原生页而不是 web-view 页。
  if (declared[0] && declared[0].includes('webview')) {
    fail('启动页不能是 web-view 页，否则容易被判定为纯网页套壳：' + declared[0]);
  }

  const pageDirs = walk(path.join(MP, 'pages')).filter((f) => f.endsWith('.js') && !f.endsWith('.json'));
  for (const file of pageDirs) {
    const rel = path.relative(MP, file).replace(/\.js$/, '').split(path.sep).join('/');
    if (!declared.includes(rel)) fail('磁盘上存在未在 app.json 声明的页面：' + rel);
  }

  // 小程序 web-view 需要 sitemapLocation 指向存在的文件。
  if (appJson.sitemapLocation && !fs.existsSync(path.join(MP, appJson.sitemapLocation))) {
    fail('sitemapLocation 指向的文件不存在：' + appJson.sitemapLocation);
  }
}

// ---- 5. 占位符 ----
const projectConfig = path.join(MP, 'project.config.json');
if (fs.existsSync(projectConfig)) {
  const config = JSON.parse(fs.readFileSync(projectConfig, 'utf8'));
  if (!config.appid || String(config.appid).includes('REPLACE_WITH')) {
    note('project.config.json 的 appid 仍是占位符，提交前必须换成真实 AppID');
  }
  if (config.setting && config.setting.urlCheck === false) {
    note('urlCheck 被关闭；本地调试可以，上传前请改回 true，否则线上域名错误不会暴露');
  }
}

const configJs = path.join(MP, 'utils', 'config.js');
if (fs.existsSync(configJs)) {
  const source = fs.readFileSync(configJs, 'utf8');
  if (source.includes('REPLACE_WITH_YOUR_DOMAIN')) {
    note('utils/config.js 的 h5BaseUrl 仍是占位符，发布前必须换成已备案的 HTTPS 域名');
  }
}

// ---- 6. web-view 不硬编码地址 ----
const webviewWxml = path.join(MP, 'pages', 'webview', 'webview.wxml');
if (fs.existsSync(webviewWxml)) {
  const source = fs.readFileSync(webviewWxml, 'utf8');
  if (/src\s*=\s*"https?:/.test(source)) {
    fail('web-view 的 src 写死了地址，应改用 utils/config.js 里的 h5BaseUrl');
  }
  if (!/web-view/.test(source)) fail('webview 页面没有 web-view 组件');
}

// ---- 输出 ----
console.log('[构建校验] 已检查 JSON ' + checked.json + ' 个、JS ' + checked.js +
  ' 个、WXML ' + checked.wxml + ' 个、WXSS ' + checked.wxss + ' 个');
for (const item of notes) console.log('[提醒] ' + item);
if (problems.length) {
  for (const item of problems) console.error('[错误] ' + item);
  console.error('[结果] 未通过，共 ' + problems.length + ' 个问题');
  process.exit(1);
}
console.log('[结果] 通过');
