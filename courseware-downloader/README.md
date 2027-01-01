# 课件下载脚本合集（超星学习通 / 一网畅学）

把本人已选课程里**本来就能在线查看**的课件保存下来，方便离线复习。
目前包含两个平台、两套脚本，每套都有「油猴版」和「控制台版」，按需选用即可。

| 平台 | 域名 | 油猴版（自动） | 控制台版（免安装） |
| --- | --- | --- | --- |
| 超星学习通 | `*.chaoxing.com` | [`chaoxing-download.user.js`](./chaoxing-download.user.js) | [`chaoxing-ppt-download.js`](./chaoxing-ppt-download.js) |
| 上海理工大学 一网畅学（Tronclass） | `1906.usst.edu.cn` | [`tronclass-download.user.js`](./tronclass-download.user.js) | [`tronclass-ppt-download.js`](./tronclass-ppt-download.js) |

> ⚠️ `1906.usst.edu.cn` 不是超星学习通，而是学校自建的 Tronclass 平台，两个平台的接口完全不同，不要混用脚本。
> 其他学校的 Tronclass 域名不同，需要修改油猴脚本的 `@match` 后使用。

## 目录

```
courseware-downloader/
├── chaoxing-download.user.js    # 学习通 油猴版
├── chaoxing-ppt-download.js     # 学习通 控制台版
├── tronclass-download.user.js   # 一网畅学 油猴版
├── tronclass-ppt-download.js    # 一网畅学 控制台版
├── README.md
└── LICENSE
```

---

## 通用用法

### 油猴版（推荐，装一次长期用）

1. 浏览器安装 **Tampermonkey**：
   - [Chrome 版](https://chromewebstore.google.com/detail/tampermonkey/dhdgffkkebhmkfjojejmpbldmpobfkfo)
   - [Edge 版](https://microsoftedge.microsoft.com/addons/detail/tampermonkey/iikmkjmpaadaobahmlepeloendndfphd)
2. 点 Tampermonkey 图标 → **添加新脚本**
3. 把编辑框里的模板**全部删掉**，粘贴对应 `.user.js` 的完整内容
4. `Ctrl+S` 保存

之后正常打开课程页面，脚本会自动扫描并下载，右下角会出现面板。

### 控制台版（不装扩展）

1. 打开能看到课件的课程页面
2. 按 `F12` → 选 **Console（控制台）**
3. 粘贴对应 `.js` 全文，回车
4. Chrome 首次会提示「不要粘贴你不理解的代码」，按提示输入 `allow pasting` 回车即可

### 浏览器批量下载提示

一次自动触发多个文件时，Chrome 会在**地址栏右侧的下载图标**上显示蓝点/提示：

1. 点开下载图标
2. 选择 **「继续允许自动下载多个文件」**
3. 点 **「完成」**

如果没允许，后面的文件会被浏览器拦下。

---

## 一、超星学习通（Chaoxing）

### 原理

学习通每个课件附件都带一个 32 位 `objectid`。页面虽然没有下载按钮，但接口
`/ananas/status/{objectid}` 会返回老师上传的原始文件（pptx / pdf / docx）直链。
脚本把「翻页面 → 找 objectid → 请求接口 → 保存文件」这套流程自动化。

### 用法

- **油猴版** [`chaoxing-download.user.js`](./chaoxing-download.user.js)：
  匹配 `*://*.chaoxing.com/*`。正常打开学习通、点章节翻课件即可自动下载本页还没下过的附件；
  下载过的 `objectid` 记在浏览器本地，刷新、来回翻章节都不会重复下。
- **控制台版** [`chaoxing-ppt-download.js`](./chaoxing-ppt-download.js)：
  在能看到 PPT 的章节学习页粘贴运行，会自动扫描本页并下载。

### 控制台命令

| 命令 | 作用 |
| --- | --- |
| `CX.scan()` | 重新扫描本页课件 |
| `CX.list()` | 只列出本页课件 |
| `CX.download()` | 下载本页未下载的课件 |
| `CX.get(0)` | 只下载列表第 0 个 |
| `CX.all()` | 下载本页全部 |
| `CX.pdf()` | PPT 被锁死时的兜底：把当前页幻灯片图片合成 PDF |
| `CX.auto()` | 整门课逐章自动跳转下载 |
| `CX.autoStop()` | 停止整门课自动下载 |
| `CX.reset()` | 清空「已下载」记录 |
| `CX.panel()` | 打开右下角面板 |
| `CX.raw(0)` | 打印接口原始返回，排查问题用 |
| `CX.help()` | 查看全部命令 |

### 注意

- **PPT 被锁住**：少数老师给课件加锁，接口里只剩图片。把 PPT 从第一页翻到最后一页让图片都加载出来，
  再执行 `CX.pdf()`，脚本会用 canvas 重压成 JPEG 并手工拼成 PDF。
- **只下到 PDF 没 pptx**：说明老师上传后平台只保留了转码 PDF，平台上不存在原始 pptx。
- 直链有有效期，过期会返回错误页；执行 `CX.reset()` 后刷新页面重下。
- 提示「直接抓取失败，改在新标签页打开」是文件服务器没开跨域许可时的正常兜底，在新标签页 `Ctrl+S` 另存即可。

---

## 二、一网畅学（上理工 1906 / Tronclass）

### 原理

| 步骤 | 接口 | 作用 |
| --- | --- | --- |
| 1 | `GET /api/course/{courseId}/courseware-activities` | 课程「课件」页的条目列表 |
| 2 | `GET /api/activities/{activityId}` | 条目详情，`uploads` 是附件 |
| 3 | `GET /api/uploads/{uploadId}/blob` | 原始文件下载流（302 到文件存储，带 `Content-Disposition`） |

第 3 步是跨域重定向，`fetch()` 读不到内容，所以脚本用隐藏 `<iframe>` 导航触发浏览器下载；
当前课件页不会跳走，文件名由服务器返回的原始文件名决定（无法在脚本里改名）。

> 有些老师会把 PPT/PDF 设成「不允许下载」（`allow_download: false`），页面上只有「查看文件」。
> 脚本走的是预览本身使用的同一个 `blob` 文件流。请只用于自己已选课程的离线复习，不要二次传播。

### 用法

- **油猴版** [`tronclass-download.user.js`](./tronclass-download.user.js)：
  打开 `https://1906.usst.edu.cn/course/<课程号>/courseware#/`，自动扫描并下载文档类课件。
- **控制台版** [`tronclass-ppt-download.js`](./tronclass-ppt-download.js)：
  在课程「课件」页粘贴运行，2.5 秒后自动开始下载文档类课件。

面板按钮：**扫描 / 下载文档 / 全部附件 / 重置**，每行右侧还有单独的「下载」按钮。
默认只下文档类（ppt / pptx / pdf / doc / docx / xls / xlsx 等），zip 等大附件会被跳过。

### 控制台命令

| 命令 | 作用 |
| --- | --- |
| `TC.scan()` | 重新扫描当前课程课件 |
| `TC.list()` | 打印课件列表 |
| `TC.download()` | 下载未下载的文档类课件 |
| `TC.ppt()` | 只下载 `.ppt` / `.pptx` |
| `TC.all()` | 下载全部附件（包括 zip 等大文件） |
| `TC.get(0)` | 只下载列表第 0 个 |
| `TC.reset()` | 清空本课程的下载记录，之后可重新下载 |
| `TC.raw()` | 打印接口原始返回，排查问题用 |
| `TC.panel()` | 显示右下角面板 |
| `TC.help()` | 查看全部命令 |

### 配置 `TC.cfg`

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `autoDownload` | `true` | 打开课件页后是否自动开始下载 |
| `documentsOnly` | `true` | `TC.download()` 是否只下文档；设成 `false` 连 zip 一起下 |
| `delay` | `1600` | 两个文件之间的间隔（毫秒） |
| `autoDelay` | `2500` | 自动下载前等待（毫秒） |

例：

```js
TC.ppt()          // 只下 PPT
TC.all()          // 连 zip 等所有附件一起下
TC.reset()        // 清空记录后重新下载
```

### 注意

- 面板状态显示「已提交」只表示下载请求已交给浏览器，不代表文件已经写完；
  在浏览器下载栏查看进度，出现 `.crdownload` 时等它完成即可。
- 被「自动下载多个文件」拦下时，按上面的通用提示允许一次；或点面板的「下载文档」再试。
- 重复下载会多出 `_2` 文件，Chrome 不会覆盖同名文件。
- 面板/脚本没反应时检查：① 已登录 ② 地址是 `/course/<课程号>/courseware` ③ 控制台是否有 `[一网畅学课件]` 日志。
  接口返回非 JSON 一般是登录过期，刷新重新登录即可。

---

## 说明

- 脚本只下载你本人已选课程里本来就能在线查看的课件，仅供个人离线学习；课件版权属于授课老师，请勿二次传播。
- 脚本不修改任何课程数据，也不绕过登录；只读取当前登录会话可见的课件和预览文件流。
- 平台接口可能随版本更新而变动；如失效，可在 Issue 里反馈接口返回（请自行打码个人信息）。

## License

MIT
