# AGENTS.md — softpal webgame 项目宪法

改动本项目的任何代码/资源/部署之前，先读这份文件。里面的每一条都是实际踩过坑验证出来的，违反一次就浪费几小时。

## 1. 项目布局

- `frontend/` 是纯公共前端 + 引擎壳（`pkg/`、`main.js`、`index.html`、`style.css`、`server.py`、`start.sh`、`.certs/`），不再存放单部游戏的 `static/`
- 所有游戏资源包统一放在 `games/<游戏名>/`（如 `games/tenmao1/`、`games/tenmao2/`），各含 `game.spk` + `game.json`（均在 `.gitignore` 中）
- **单端口（8123）托管全部游戏**：打开 `https://<IP>:8123/` 自动展示游戏库选择页，进入 `/?game=tenmao1` / `/?game=tenmao2` 启动对应游戏；OPFS 缓存、localStorage 存档与 IndexedDB 槽位按 `game` ID 隔离（`tenmao1` 保留旧存储键以兼容已有存档）
- `tools/` 全部转换/打包/驱动脚本；`patches/softpal-rs/` 补丁链 + README；`upstream/softpal-rs/` 子模块（工作区故意保持 dirty，改动通过补丁表达）
- 打包源目录：1 号=`/tmp/pg2`（同名会撞，2 号用 `/tmp/g2live`），改动前先从 live spk 反解（node zlib.brotliDecompressSync，见 `/tmp/extract_spk.js`）

## 2. 部署与访问（2026-12-06 定稿：全 HTTPS）

- **单台服务器全 HTTPS**：`python3 frontend/server.py 8123`（不带 `--http` 即 TLS），证书 `frontend/.certs/server.{crt,key}`（本地 CA "Sena Local CA" 签发，SAN 含 localhost + 当前局域网 IP，有效期至 2029-03）
- 局域网访问 `https://192.168.1.53:8123/`（游戏选择页）或直达 `https://192.168.1.53:8123/?game=tenmao1` / `?game=tenmao2`；设备首次访问需安装信任 `frontend/.certs/ca.crt`（iOS：装描述文件+开信任；macOS：钥匙串信任；Android：设置里装 CA）
- **换局域网 IP 或证书过期 → 重跑 `scripts/gen-cert.sh`**（会重签 CA，设备要重装 ca.crt）
- 历史：曾用 `--http` 跑，浏览器 HTTPS-Only 模式对局域网 IP 自动升级 https → `SSL_ERROR_RX_RECORD_TOO_LONG`——这正是改全 HTTPS 的原因；`127.0.0.1`/`localhost` 豁免升级所以本地一直没暴露
- **WorkBuddy 面板预览是 Chromium 内核：打不开游戏（brotli 解码失败）且对自签证书敏感**——判断游戏好坏一律以 Firefox/Zen 实开为准

## 3. 浏览器编解码矩阵（血泪教训）

- spk 条目 `m` 字段：0=原样 / 1=zstd / 2=brotli（打包默认 brotli）。前端按 `DecompressionStream(format)` 解码，`'br'` 是无效名，必须写 `'brotli'`
- **Firefox/Zen 161+：brotli 和 zstd 都可用**（实测 sha1 一致）；**Chrome/Edge：brotli 和 zstd 都 FAIL**（Chrome 158 headless 实测，连 zstd 都不行）
- `main.js` 的 `assertCodecSupport()` 开机一次性探测并给中文报错；换浏览器≠换机器时先想到这个
- 结论：本游戏只支持 Firefox/Zen 打开。要支持 Chrome 得改 `--codec=zstd`（体积 +1.4MiB/0.8%）且只救 Chrome 130+，Firefox 用户无感——除非有硬需求否则不动

## 4. 打包（tools/pack_game.py）

- 输出 `game.spk`（逐条目压缩帧首尾相接）+ `game.json`（清单：o=spk 内偏移、r=解压后落盘偏移、c=压缩帧长、m=方法）。**json 的 `packed` 字段 = 文件大小**；日志里「打包 XX MB」是 unique 数据口径，别混淆
- version = 内容 sha1，客户端靠它重解包；brotli -q11 比 zstd -19 小 1.4MiB 但慢 10 倍
- 排除 `save/`、`*.bak`、`*.offsets`、`*.utf8`、`README.md`；`data/TEXT.DAT.utf8` 存在时替换 `data/TEXT.DAT` 且 nls=utf8，同时需要 `data/TEXT.DAT.offsets`（**重打包前布局必须还原成 utf8+offsets 形态，否则 TEXT.DAT 条目直接消失**——nls 会退回 sjis，文本全错）
- 字体：检测 `alyce*.ttf/sc_font.ttf` 做子集（used_codepoints 收三份文本变体并集），别名 fonts/game*.ttf 共享同一份字节
- **体积不能变大**是用户铁律；但恢复丢失内容（如重建空壳 pac）的合理增长要先讲清数字再动手
- 重打包直接写目标文件，期间 live 站点不可访问（约 5 分钟窗口）

## 5. pac 资源格式

- PAC 头 0x804，条目 40B：32B 名 + **size,off（先 size 后 off！）**；解析顺序写反会读到乱码 magic
- PGD3 差分=「矩形补丁」语义；条目可能带 SPRT meta（cell/offset）。**裸 AVIF 替换会丢 meta** → 引擎按整图 cell 渲染、按钮错位（1 号标题、2 号 system.pac 108 条都栽过）→ 必须 `fix_sprite_meta.py` 补回
- 差分容器两种：`AVFD`（整画布 alpha 蒙版：名长+名+AVIF）与 `AVFP`（矩形补丁：名长+名+x,y,w,h+AVIF，AVIF 载荷偏移 **24+名长**）。AVFD 蒙版的膨胀 2px 环 RGB 取透明黑就是五官黑框的根源
- 合格转换产出是混合格式：每条同时编 AVFP 与「干净 AVFD」（环色取目标图+局部 bleed）**取字节更小者**——所以成品里残留的 AVFD 条目是干净变体，不是旧 bug（判别：蒙版边缘暗环像素数）
- `encode_sprite`：PNG 与 AVIF(q55/a80) 各编一份取小，UI 位图全走 AVIF
- system.pac 里 GE 与 SPRT 混合（2 号 267 GE / 121 SPRT）；改图前先 `dump-pgd` 导 PNG，AVIF 条目会报 browser-only，手工剥 20B SPRT 头再交给 PIL
- 1 号差分黑环修复参数：q55/a80（用户指定档位），face 844P/8D、st 1366P/224D、ev 115P/53D

## 6. 差分转换管线（三步，顺序固定）

1. `avfd-export <游戏目录> --work _w [--pac st1] [--only 前缀]`：PGD3 差分链 → raw RGBA + index.tsv（patch 列=矩形）
2. `avfdify_pac.py <目录> --work _w`：base→AVIF + 差分→AVFD（逐条缓存可续跑）
3. `avfp_convert.py --work _w --game <AVFD版目录> --out <stage> --pac st`：AVFD→AVFP/干净AVFD 取小
- **face1/st1 是同命名空间追加包（条目与 face/st 完全重名、内容不同）**：链收集/base 解析必须同 pac 优先（avfd_export.rs 的 per_pac + read_entry_in），否则 0 链
- **引擎查找顺序**：注册版 SoftPAL → `last_path_wins(true)` → 反转查找 → st1/face1 覆盖 st/face。空壳追加包=引擎静默用旧版兜底
- 磁盘管理：st 级别的 raws 50-62GB，磁盘紧张时「转完即删」串行；`--pac` 过滤可单独导一个 pac
- 质量档 q55/a80、avfdify 用 q60/a100（保真以 avfp_convert 为准）

### 黑环（黑点）根源链与覆盖矩阵（必读）

第一代移植把原版 PGD3 矩形差分改写成「整画布 alpha 蒙版 AVFD」，蒙版膨胀 2px 环的 RGB 取了透明黑 → 合成后五官/轮廓外侧出现黑框。**PGD3 原件是唯一无污染源**：
- 1 号原件快照：`~/Downloads/転性魔王さまは勇者に勝てない！ AI汉化.tar.zst`（内层 ev.pac=232MB、sd.pac=69MB、st.pac 等都是 PGD3/GE 原件，文件日期 2024-11-29）；源目录里的 `_pac_before_avfp` 备份**已经是**改写后的 AVFD，不是原件
- 2 号原件：`_pac_before_avfp2/` 与原始 zip
- 覆盖矩阵（1 号 spk 现状）：st.pac 1590 条旧 AVFD 全部被 st1 覆盖 ✓；face.pac 852 条全部被 face1 覆盖 ✓；**ev.pac 168 条旧 AVFD、sd.pac 80 条旧 AVFD 无追加包覆盖 → 黑环残留**（用户 12-06 截图实证）。修法=用原件快照跑三步管线重编 ev/sd（avfp_convert --game 指向现用 AVFD 版目录以保留 base AVIF）
- 逐 pac 扫描命令：解出 pac 后按条目前 4 字节统计 `AVFD/AVFP/PGD3/GE ` 分布；`st1/face1` 里残留的少量 AVFD 是「干净变体」（环色取目标图），不是 bug
- **追加包是否已是真值，用「重编一次看 md5」判定**：`avfp_convert --work <原件导出的 raws> --game <现用目录>` 产物若与线上 pac 逐字节相同，说明追加包本来就是 PGD3 真值编码，黑环不在这里。1 号 12-06 实测：st1 1704 条 / face1 852 条重编后 0 字节变化 → st1/face1 无罪
- **`st.pac` / `face.pac` 在 1 号是死数据**：1744 / 872 条目与 st1/face1 **100% 重名**，`last_path_wins` 下永远被后者覆盖（压缩后仍占 12.6 MB）。**不要删**——保留原版两段式加载结构，删了没有体积收益以外的任何好处，却有兜底语义风险
- 立绘「眼睛黑纹」是**原画设计**（魔王碎裂纹红瞳），不是伪影：真值 raws 放大即可确认，别再当 bug 查


## 7. 文本链路

- TEXT.DAT 加密：`$` 头 16B + payload 4 字节块循环左移+双 XOR（引擎 decrypt.rs 同算法）；汉化明文是 **GBK，解码必须 gb18030**（A1AA 是其扩展位）
- `text2_utf8.py`：明文 → utf8 + 偏移表；引擎按原始 SJIS 偏移取文本，靠 offsets 表翻译
- 2 号三变体：`TEXT.DAT.utf8`（主）/`.gemini`/`.orig` + 对应 offsets；HUD「文本语言」按钮改 `localStorage.sena.textVer` + reload；`main.js resolvePath` 按路径重定向（改 resolveEntry 没用——readRangeSync 按原 path 读 spk）
- **SYSTEM.INI 可能是「一行坏、整份废」的混合编码**：汉化包会直接把原版 Shift-JIS 里的个别字符串（2 号是 `PRODUCT_NAME`）用 GBK 覆写进去，同一文件并存两种编码，任何单编码严格解码都失败 → 配置整体回退默认值（2 号实测：文本窗完全不显示）。0018 起 `parse_system_ini` 改为「整份单编码快速路径 → 失败才按行修复（ASCII 直通，其余行 SJIS/UTF-8/GBK 全试并按假名+私用区打分）」，正常文件开销不变
- 弹窗确认语不在脚本/TEXT.DAT，在 `system.pac/POP_STRING.PGD`（336×504 横条 18 句，28px 行距，逐行对齐）；是/否按钮 `POP_YES/NO.PGD` 三帧胶囊

## 8. 音频/视频

- 断音根因：vendor/cpal WebAudio 8 worker 由 ended 事件驱动，主线程卡顿→游标落后→buffer 重叠；修复=游标 clamp `max(cursor, now+0.005)`
- MPEG-1 表情动画 → `ffmpeg -c:v hevc_videotoolbox -b:v 3M -tag:v hvc1 -pix_fmt yuv420p -r 48`（**-r 48 必须加**，否则掉回 24fps）；内容替换进 pac、名字不变，引擎按内容 ftyp 自动切 <video> 硬解链；macOS 新版 Firefox/Zen 已支持 HEVC
- 音量默认：voice 100 / bgm 70 / master 100（runtime.rs）

## 9. wasm 构建

- `./scripts/build-wasm.sh [--debug|--release]`；成品一律 release（debug 29.7MB vs release 13.9MB，帧率差数倍）
- wasm-bindgen 不在 PATH 时回退 `~/.cargo/bin`（管道会吞退出码，已修）；vendor/cpal 每次构建整份铺进 submodule（旧的移成 .old 保留现场）
- avfd-export/dump-pgd 等工具：`cargo build --release -p pal-vm --features cli --bin <name>`
- PIL 的 AVIF `quality` 是 0-100 越大越好，与 avifenc 量纲不同

## 10. 补丁链（改引擎代码必读）

- 0001–0005 = 相对上游 HEAD 的完整 diff；**0006 起是增量 hunk**。`scripts/export-patches.sh` 只重生成 0001–0005 且先 `rm -f *.patch`——**直接跑会删掉 0006+，禁跑**
- 新增增量补丁（0015 流程）：`git archive HEAD` 干净树 → 顺序 apply 全链 → **先 commit 成基线**（git apply 不进 index，不 commit 会把整链算进增量）→ rsync 当前树（目录名不带尾斜杠）→ `git add -A && git diff --cached --binary > 001N-xxx.patch` → 干净树全链重 apply 验证
- `vendor/cpal` 不进补丁（主仓库跟踪）；`.cargo/config.toml` 也不进
- 补丁 README 要同步登记每条补丁的内容与教训

## 11. 引擎行为关键事实

- archive.dat = 管道分隔的搜索路径表；注册版走 `last_path_wins`（反转查找，追加包覆盖）
- 弹窗/菜单等多状态位图条目换格式前先想 cell/offset meta
- runtime 的 `system_ini()` 解析失败必须缓存（0015 已修），否则每帧同步重读 spk + 吞鼠标边沿
- UI 图别放标题/每帧重绘路径（wasm AVIF 软解 ~10ms/张掉帧史；现走浏览器原生解码但教训保留）

## 12. 调试验证（drive.py）

- Marionette 驱动 Firefox/Zen headless：`python3 tools/drive.py <url> <outdir> <steps.json>`；步骤 click（真实指针）/sclick/cclick（合成）/cclick_js（HTML 元素）/key/keydown/keyup/wait/shot/js/logs
- **WebDriver key 的 value 必须单码点**：Enter 是 `\uE006`，写 "Enter" 直接报错；键盘事件挂在 canvas 上，需先点击 canvas 获得焦点
- **settled 标题菜单不响应任何合成输入**（Zen 1.25.1b 与全新 Firefox 同样，两代游戏同样，debug/release wasm 同样）——环境级限制，不是游戏坏了；真用户交互不受影响。headless 进游戏走 HUD 存档加载路线
- 每次运行 = 全新浏览器会话，别假设上一步的页面状态还在
- HUD/HTML 层的东西用 cclick_js 驱动才可靠

## 13. 已知遗留（别误判为新 bug）

- 1 号 extra 菜单按钮左裁：引擎 place_sprite 渲染 bug，原版资源同样中裁，extra 功能本身正常
- CG 全解锁存档已从包中移除，用户浏览器 localStorage 里的旧全解锁数据是用户自己的
- 1 号 sound 面板离线逐帧已核对，实机截图未复核
- **ADV 工具栏显形 mirror 的 peer 只能取「按钮表 index >= 14 的名牌贴片（VOICE/REC）+ 脚本显式设过 alpha 的按钮」**。名牌贴片渐显是直接改 sprite alpha、`entry.alpha` 恒为 0，若用 `entry.alpha > 0` 去筛 peer 会得到 0，整条工具栏连同 Q.Save/Q.Load 一起消失（0017 首版就这样回归过，已修）
- 工具栏控件（index 0..13）永远只做跟随者，不能参与 peer 计算——否则它自己的镜像 alpha 会回灌，把工具栏冻结在贴片最后一次的透明度上

## 14. 工作方式

- 用户原则：**宁可真红不可假绿**——绝不掩盖失败、修复必须端到端验证才算完
- 用户偏好中文回复 + 详尽多段式分析
- 体积红线、质量档位（q55/a80）是用户拍板的，改前先问

## 15. 差分编码方案定论（已全量实测，勿再重试 XOR）

917 条差分（ev/sd 的 PGD3 原件真值 raws）每条同时编所有变体后的合计体积：

| 方案 | 合计 | 相对 AVFP | 胜出条目 |
|---|---|---|---|
| **AVFP 矩形补丁（有损 q55/a80）** | **19.08 MB** | 1.00× | 多数 |
| 干净 AVFD 整画布（有损，同档） | 与上者取小 | ≈ | ev 53/168 |
| AVIF 全帧（每条导整帧，有损） | 22.22 MB | 1.16× | 7 条（共省 1,666 B） |
| XOR 有损（矩形范围 final⊕base） | 46.21 MB | 2.42× | 0 |
| XOR 无损（全图，解码域） | 66.00 MB | 3.46× | 0 |
| XOR 无损（全图，raw 域） | 67.15 MB | 3.52× | 0 |
| 残差有损（final−base+128） | 49.29 MB | 2.58× | 7 条但 PSNR 6 dB 崩坏 |
| 原版 GE 残差流 + XOR | 69.3 MB | 3.63× | 0 |

- **结论：只用「AVFP 矩形补丁 vs 干净 AVFD 逐条取小」，XOR 任何变体都不进决赛**（取小机制本身是单调的，多一个变体只会更小或不变，所以保留取小、排除 XOR）
- **XOR 只能在解码后的像素域做**：AVIF/AV1 是熵编码码流，字节与像素无对应，两个码流异或得到的是非法语法
- **参照关系只在解码端存在**：AVIF 是静图封装、只有帧内预测，语法里没有参考帧，编码器看不到 base → 「相对 base」一分码率都省不下来
- **XOR 反而更大有三个原因**：① 必须无损才可逆（有损会让 bit 翻转搬高位，+1 变成 +64 → 可见色块）；② XOR 图在变化区是高频噪声，AV1 帧内预测/变换完全失效；③ 未变化区的零块收益抵不过噪声区膨胀
- 原版 PGD3 的 xor 语义 = `image.rs` 的 `xor_pgd3_stream`（GE 行预测残差流解压后与 base 逐位异或）；它的 69.3 MB 与我们无损 AVIF XOR 的 67.2 MB 几乎相同 → 这是「差分信号」的熵下限，换编码器也压不下去
- 真要让「以另一帧为基准」产生收益，只能上视频 inter 预测（AV1/HEVC inter + 参考帧），AVIF 做不到

## 16. 全量重打包（不要 append）

- `pack_game.py <源目录> <输出目录>`：brotli `-q11` 重打全包；自动跳过 `_`/`.` 开头目录、`.bak/.offsets/.utf8`、`README.md`；字体按实际码位切子集并生成三个别名
- **append 会在 spk 尾部留下旧条目的死字节**：1 号曾 187.4 → 220.76 MB（多 33 MB）。正确做法=全量重打包
- 12-06 实测：raw 247.19 MB → packed **178.66 MB**（原 187.4 MB，比 append 版少 42.1 MB）
- manifest 字段语义：`o`=压缩域偏移、`c`=压缩长度、`n`=解压后原始大小、`r`=**解压后合成大文件中的位置（raw 布局）**。`r` 与 spk 压缩布局无关，改压缩布局时**绝对不要动 r**（错设会触发「本地缓存不完整」死锁，客户端只能清缓存）
- 客户端缓存复用条件：`cached.version === manifest.version && cached.packed === manifest.packed`；`packed` 变了就整包重下，所以 layout 改动不必伪造 version
- 源目录必须带 `data/TEXT.DAT.utf8` + `TEXT.DAT.offsets`：缺了会走 SJIS 回退并警告「脚本偏移将失效」。**不要拿 spk 解包物当打包源**（TEXT.DAT 已被替换过，会二次处理）
- 换 pac 后重打包的标准流程：`rsync 源目录 → /tmp/stage` → 用转换产物覆盖对应 pac → pack_game → `curl /static/game.json` 核对 version/raw/packed → 有头 drive 端到端跑一遍

## 17. 文本表（TEXT.DAT）与字体子集：2 号「没有文本框」的根因

### 症状与误判
2 号进正片后完全没有对话框、没有任何文字，但立绘/转场正常。曾怀疑脚本卡死、wasm 版本、分辨率——都不对。**脚本是正常的**：opcode trace 显示 `ext_0002_0002.text` 被调用，参数 `[0, 358129, 358120, 2011]`（body/name/voice），随后 `wait request=Click`。是**文本解析返回空**，所以文本框不画。

### 根因：包里打包了错版本的 TEXT.DAT
| 项 | 错版本（包内旧） | 正确版本（源目录） |
|---|---|---|
| 大小 | 418,235 | **654,474** |
| 记录数 | 9,527 | **18,130** |
| `Text.dat.offsets` 的 `old` 域 | 20~301,597 | — |
| 脚本偏移 358,120 | 落在字符中间 | **记录起点 + 4 是 `莉莉`** |

`resolve_script_string` 先用 `remap_text_offset` 把脚本偏移映射到 UTF-8 偏移。358,120 > 表内最大 old(301,597)，被算成 `418179+56523=474702`，**超出文件长度** → `None` → 文本空。

**判据（下次别再翻车）**：脚本偏移必须能在 `Text.dat.offsets` 的 `old` 域内二分；若最大脚本偏移 > 表内最大 old，说明文本表与脚本不同代。源目录里 `data/SCRIPT.SRC` 与 `data/TEXT.DAT` 的时间戳同批（汉化组一起发布）才是配套的。

### pack_game.py 的两个硬编码（已修，0018 之后）
1. **头长度**：原来写死 `position = 0x10`。2 号表头是 `_TEXT_LIST__7%` + NUL 填充 = **20 字节**，按 16 读会让每条记录错位 4 字节。现改为正则 `[\$_]?TEXT_LIST__\d+%` 匹配后跳过 NUL 填充。
2. **编码**：原来固定 `decode("shift_jis")`。2 号 `TEXT.DAT` 已是真 UTF-8，按 SJIS 解得到的是错字码位。现改为 `decode_text_table()`：整表先严格试 UTF-8，失败才回退 SJIS（老汉化版行为不变）。

后果有多严重：未修前，按包内子集字体算，新文本需要的 2,669 个非 ASCII 字符里 **缺 505 个**（`⋯⺠⻆⻘⻣⻩…`），会变豆腐块。

### 打包 2 号（或任何含 `data/TEXT.DAT.utf8` 的游戏）的正确姿势
1. **源必须是线上包解包物**，不能是游戏源目录：源目录的 `st.pac` 是旧 AVFD 合并版（4,608 条 AVFD），会把黑点治好的成果打回去；线上是 st(AVFP)+st1(AVFP) 两段。
2. 放 `data/TEXT.DAT.utf8`（新文本）+ `data/TEXT.DAT.offsets`（`old`=原文件偏移的映射表）。**只有这两个文件存在时 pack_game 才会附带 `Text.dat.offsets` 条目**（它按 `data/TEXT.DAT.offsets` 复制过去）；只替换 `data/TEXT.DAT` 会丢偏移表。
3. **删掉 `fonts/` 目录**：`FONT_ALIASES` 只在别名缺失时才追加，stage 里若已有 `fonts/game*.ttf`（旧子集），新子集不会替换它们，结果是包里两套字体、引擎读到缺字的那套。删掉后 pack_game 用 `sc_font.ttf`（完整 14.8 MB）重新子集并生成三个别名。
4. 打包后核对：`data/TEXT.DAT`=921,758、`Text.dat.offsets`=145,040、四个字体别名同字节（2,000,404）、`st.pac`/`st1.pac` 与旧包逐字节一致。

### release 构建把 debug 日志编译期裁掉了
`Cargo.toml` 里 `log = { features = ["release_max_level_warn"] }`，所以 `log::debug!` 在线上包**全部消失**，`?trace=script` 什么都不会打印（`vm_trace` 用的正是 debug）。线上能看到的 trace 全是 `log::warn!`。要看 opcode trace 必须用 debug 构建，或者临时把 `vm_trace` 提到 warn + 加运行时闸门（诊断完必须删，别留）。

### 字体子集必须并上 uif_config.json 的 substitution 字符（否则成片空白）
AI 汉化（CialloHook）在**运行时**按 `uif_config.json` 的 `character_substitution`
把表内源字符逐字换成目标字符（`這→这`、`麼→么`、`堯→啊`、`親→你`，2 号共 782 对）。
磁盘上的 `TEXT.DAT` 只有源字符，**目标字符一个都不在里面**。只按 TEXT.DAT 取码位
就会让子集缺一大片简体字：2 号实测「别 / 这 / 么 / 过 / 关 / 啊」全被画成空白
（画面上「能不能　　敷衍地就想　　　来！？」，缺的正是这些字）。

`used_codepoints()` 现在把 `character_substitution.source_characters` 与
`target_characters` 一并并入码位集（3,636 → 4,756 个），并保留 `TEXT.DAT.utf8`
主版 + 全部 `.utf8.*` 变体的码位。

**旁证**：删除 `TEXT.DAT.utf8.gemini/.orig` 变体后这个坑才暴露——变体的码位集
恰好覆盖了一部分简体目标字，把问题掩盖成了「删变体才坏」。别把变体当字体补丁用。
