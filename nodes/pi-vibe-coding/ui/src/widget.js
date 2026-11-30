/**
 * pi-vibe-coding 自定义 UI 组件（module 模式，ui.apiVersion: 1）
 *
 * 契约：默认导出 mount(el, props) => { update(props), unmount() }
 *
 * 本文件是「源码」，实际加载的是 ui/build.py 打包 vendor（marked + DOMPurify）
 * 后的单文件 ui/node-widget.js；改完本文件执行 `python3 ui/build.py` 重新构建。
 *
 * 功能：
 *  - 红绿灯状态灯：红=failed / 黄=running / 绿=success，未点亮为灰
 *  - 参数区：工作目录 / 模型（单行输入）；任务参数为 Markdown 渲染预览，点击弹出编辑框
 *    （弹窗内编辑原始绑定串/文本，保存写回 config.params）。带来源标注（⚡ 流水线参数
 *    显示真实值）。Studio 编辑态（含运行中）均可编辑——运行中修改写回流水线模板，
 *    仅影响下次运行；回放态（查看历史执行）onParamsChange 缺省 → 只读
 *  - 运行时信息：git 分支 / 实际模型（🧠 provider/id，get_state 上报；参数留空时标
 *    「pi 默认 ·」前缀，未上报显示占位）/ pi 会话 ID（一键复制终端恢复命令）
 *  - 工具统计：skills / MCP 工具 / 内置工具 三组徽章（名称×次数）
 *  - 迷你聊天预览：微缩气泡显示最近 4 条消息 + 思考中实时指示，点击打开详情弹窗
 *  - 结论区：pi 的最终结论直接渲染在卡片上（Markdown，有结论才出现）
 *  - 详情弹窗：技能与工具统计区 + 完整对话气泡（Markdown 完整渲染：marked GFM + DOMPurify 防 XSS）
 *  - 工具调用块：聊天流内单行摘要（✓/✗ 工具名 · 入参主字段 ⏱ 耗时 ▸），点击弹出
 *    工具详情弹窗（入参 JSON 美化 + 输出纯文本，不入 marked；遮罩/✕/ESC 三种关闭）
 *  - 纯执行模式：无任何输入交互（不能发消息/提问/完成/中止），pi 回合结束自动置成功

 主题：深色硬编码已按浅色主题适配方案（widget-light-theme-audit ③.4 D 类）语义化为
 var(--nw-* / --status-*，深色原值兜底)——兜底值=原值，旧 Studio 与深色模式观感零变化；
 accent 色（indigo/琥珀/青/绿结论区）与影院遮罩（全屏 rgba(0,0,0,x) + #0f172a 深面板）
 为功能性深色，刻意保留不动。
 *
 * 数据通道：节点运行期间，入口脚本在本机起只读 HTTP 桥并在执行日志打印
 *   VIBE_BRIDGE url=http://127.0.0.1:<port> token=<token>
 * 本组件通过 Studio 执行日志 API（同源 cookie 认证）解析该行获得桥地址，
 * 之后轮询桥接口 GET /state（messages / tool_stats / conclusion）。
 * 节点非 running 时降级为只读模式（数据源 outputs：conclusion / tool_stats /
 * model / session_dir 等）。1.4.0 起 outputs 不再携带 transcript（防执行日志爆炸）。
 *
 * 1.5.0（回放态对话可见）：运行结束后按需拉取落盘的 transcript 文件——
 * `outputs.transcript_file` 路径 + 同源 `GET /api/v1/media/file?path=...`（浏览器自动带
 * flowx_token cookie，不加 Authorization 头）→ 与运行期同一套气泡渲染路径（工具块单行
 * 摘要 + 点击弹窗、模型行、结论、错误条）。transcript 依旧不回到 outputs / 执行日志：
 * 拉取失败（403 白名单外 / 404 文件不存在 / 解析失败 / 离线）退回原路径提示并附原因。
 */

const STATUS_META = {
  running: { color: 'var(--status-running, #facc15)', label: '运行中' },
  success: { color: 'var(--status-success, #34d399)', label: '成功' },
  failed: { color: 'var(--status-error, #fb7185)', label: '失败' },
  skipped: { color: 'var(--status-skipped, #475569)', label: '跳过' },
  idle: { color: 'var(--status-idle, #64748b)', label: '空闲' },
}

const BRIDGE_RE = /VIBE_BRIDGE\s+url=(\S+)\s+token=(\S+)/

// 回放态 transcript 直读出口（Studio 媒体白名单内的任意文件，见 media_handler.go）
const REPLAY_MEDIA_URL = '/api/v1/media/file?path='

// 回放态 transcript 拉取缓存（模块级，跨 mount 共享）：
//   key = `<execution.id>|<nodeId>|<数据源 URL>`  （URL 含 transcript_file 全路径）
//   值  = { key, messages, state: 'loading'|'ok'|'error', error }
// 同一 key 只拉一次——单份 transcript 上限 ~1.6MB，避免打开弹窗/重渲时重复下载。
const replayCache = new Map()

// 注入一次：黄灯闪烁动画 + .vibe-md（marked 渲染产物）的暗色主题样式
const WIDGET_STYLE_ID = 'vibe-widget-style'
const WIDGET_CSS = `
@keyframes vibe-blink{0%,100%{opacity:1}50%{opacity:0.15}}
.vibe-md{white-space:normal;word-break:break-word;font-size:inherit;line-height:1.6}
.vibe-md>*:first-child{margin-top:0}
.vibe-md>*:last-child{margin-bottom:0}
.vibe-md h1,.vibe-md h2,.vibe-md h3,.vibe-md h4,.vibe-md h5,.vibe-md h6{margin:8px 0 3px;font-weight:600;line-height:1.4}
.vibe-md h1{font-size:16px}.vibe-md h2{font-size:14px}.vibe-md h3{font-size:13px}
.vibe-md h4,.vibe-md h5,.vibe-md h6{font-size:12px}
.vibe-md p{margin:4px 0}
.vibe-md pre{background:var(--nw-canvas-bg, rgba(0,0,0,0.35));border-radius:7px;padding:8px 10px;margin:5px 0;overflow:auto;white-space:pre-wrap;word-break:break-all;color:var(--nw-text, rgba(255,255,255,0.85))}
.vibe-md code{font-family:ui-monospace,Menlo,monospace;font-size:0.92em}
.vibe-md :not(pre)>code{background:var(--nw-media-bg, rgba(0,0,0,0.3));border-radius:4px;padding:1px 5px}
.vibe-md ul,.vibe-md ol{margin:4px 0;padding-left:20px}
.vibe-md li{margin:2px 0}
.vibe-md li>ul,.vibe-md li>ol{margin:1px 0}
.vibe-md li input[type=checkbox]{margin:0 5px 0 -14px;vertical-align:middle}
.vibe-md blockquote{border-left:2px solid var(--nw-border, rgba(255,255,255,0.25));padding:1px 0 1px 9px;margin:5px 0;color:var(--nw-text-dim, rgba(255,255,255,0.65))}
.vibe-md a{color:#60a5fa;text-decoration:underline}
.vibe-md hr{border:none;border-top:1px solid var(--nw-border, rgba(255,255,255,0.12));margin:7px 0}
.vibe-md table{border-collapse:collapse;margin:6px 0;font-size:0.92em}
.vibe-md th,.vibe-md td{border:1px solid var(--nw-border, rgba(255,255,255,0.18));padding:3px 8px}
.vibe-md th{background:var(--nw-input-bg, rgba(255,255,255,0.06))}
.vibe-md img{max-width:100%;border-radius:6px}
.vibe-md del{opacity:0.6}
.vibe-md summary{cursor:pointer}
.vibe-tool-row{cursor:pointer;border-radius:6px;padding:2px 7px;transition:background .15s}
.vibe-tool-row:hover{background:var(--nw-input-bg, rgba(255,255,255,0.08))}
`

export default function mount(el, props) {
  let cur = props || {}
  let bridge = null            // { url, token }
  let live = null              // 最近一次 /state 响应
  let lastMsgIndex = 0         // 已收到的消息绝对下标（entry.i + 1）
  let liveMessages = []        // running 期间从桥增量累积的消息
  let modalEl = null
  let taskModalEl = null
  let toolDetailEl = null    // 工具详情弹窗（z-index:10001，盖在聊天 9999 / 任务 10000 之上）
  let toolDetailEsc = null   // 工具详情弹窗的 ESC 监听（关闭时必须移除）
  let msgListEl = null
  let modalMetaEl = null
  let pollTimer = null
  let discoverTimer = null
  let destroyed = false

  /* ---------------- 卡片 DOM ---------------- */

  el.style.cssText = [
    'font-family: system-ui, sans-serif',
    'background: var(--nw-surface, rgba(255,255,255,0.04))',
    'border: 1px solid var(--nw-border, rgba(255,255,255,0.08))',
    'border-radius: 12px',
    'padding: 10px 12px',
    'font-size: 11px',
    'line-height: 1.6',
    'color: var(--nw-text, rgba(255,255,255,0.85))',
    'overflow: hidden',
    'box-sizing: border-box',
    // 高度跟随外壳：固定高度模式（ui.height>0）填满；自适应模式（ui.height=0）由内容撑开
    'height: 100%',
    'min-height: 0',
    'display: flex',
    'flex-direction: column',
    'gap: 4px',
  ].join(';')

  if (!document.getElementById(WIDGET_STYLE_ID)) {
    const st = document.createElement('style')
    st.id = WIDGET_STYLE_ID
    st.textContent = WIDGET_CSS
    document.head.append(st)
  }

  // 头部：红绿灯式三灯并排（红/黄/绿），未点亮为灰色；右侧状态文字
  const header = document.createElement('div')
  header.style.cssText = 'display:flex;align-items:center;gap:5px'

  const LIGHT_OFF = '#475569'
  const LIGHTS = [
    { key: 'red', color: 'var(--status-error, #fb7185)' },
    { key: 'yellow', color: 'var(--status-running, #facc15)' },
    { key: 'green', color: 'var(--status-success, #34d399)' },
  ]
  const lightEls = LIGHTS.map((l) => {
    const s = document.createElement('span')
    s.style.cssText = 'width:10px;height:10px;border-radius:50%;flex-shrink:0;transition:background .3s'
    s.style.background = LIGHT_OFF
    return { key: l.key, color: l.color, style: s.style, el: s }
  })

  const statusLabel = document.createElement('span')
  statusLabel.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.4));margin-left:auto;font-size:10px'

  header.append(...lightEls.map((l) => l.el), statusLabel)

  /* ------- 参数区（来源标注 + 可编辑控件） -------
   * 可编辑性完全由 Studio 决定：编辑态（含流水线运行中）onParamsChange 存在 → 可编辑，
   * 改动写回流水线模板并持久化；回放态（历史执行快照）onParamsChange 缺省 → 只读。
   * 运行中修改只影响下次运行（当前执行用的是启动时物化的快照），UI 以提示说明。 */

  const editable = () => typeof cur.onParamsChange === 'function'
  const editHint = () => (cur.status === 'running'
    ? '（节点运行中：修改写回流水线模板，仅影响下次运行）'
    : '')
  const setParam = (key, value) => {
    if (!editable()) return
    const params = { ...(cur.params || {}), [key]: String(value) }
    cur = { ...cur, params }
    cur.onParamsChange(params)
  }

  const refreshers = []
  const INPUT_CSS = [
    'width:100%', 'background:rgba(99,102,241,0.08)', 'border:1px solid rgba(99,102,241,0.25)',
    'border-radius:6px', 'padding:4px 7px', 'font-size:10px', 'color:rgba(165,180,252,0.95)',
    'outline:none', 'box-sizing:border-box', 'font-family:ui-monospace,Menlo,monospace',
  ].join(';')

  // 字段标注：参数中文名 + 绑定来源（⚡ 流水线参数 / 🔗 上游节点 / ✏️ 自定义值）
  const captionOf = (key, label, hint) => {
    const src = (cur.paramSources || {})[key]
    if (src && src.kind === 'workflow') {
      return {
        text: `${label} · ⚡ 流水线参数 · ${src.paramName || ''}` + (src.paramValue !== undefined ? ` = ${src.paramValue}` : '（未定义）'),
        color: 'rgba(251,191,36,0.85)',
      }
    }
    if (src && src.kind === 'node') {
      return {
        text: `${label} · 🔗 ${src.nodeName || src.nodeId || ''} · ${src.field || ''}` + (src.runtimeValue !== undefined ? ` = ${src.runtimeValue}` : ''),
        color: 'rgba(34,211,238,0.8)',
      }
    }
    return { text: `${label} · ✏️ 自定义值${hint ? `（${hint}）` : ''}`, color: 'rgba(165,180,252,0.75)' }
  }

  const paramField = (key, label, { hint = '' } = {}) => {
    const wrap = document.createElement('div')
    const caption = document.createElement('div')
    caption.style.cssText = 'font-size:9px;margin-bottom:2px;word-break:break-all;line-height:1.4'
    const ctl = document.createElement('input')
    ctl.style.cssText = INPUT_CSS
    ctl.type = 'text'
    ctl.spellcheck = false
    ctl.addEventListener('change', () => setParam(key, ctl.value.trim()))
    const sync = () => {
      const c = captionOf(key, label, hint)
      caption.textContent = c.text + (editable() ? editHint() : '（只读）')
      caption.style.color = c.color
      ctl.disabled = !editable()
      ctl.style.opacity = editable() ? '1' : '0.7'
      ctl.title = editable()
        ? `参数绑定：输入普通值解除绑定；输入 {{ Param.xxx }} 或 {{ 节点.字段 }} 重新绑定${cur.status === 'running' ? '；运行中修改仅影响下次运行' : ''}`
        : '回放态只读（查看历史执行快照）'
      if (document.activeElement !== ctl) ctl.value = rawParam(key)
    }
    sync()
    refreshers.push(sync)
    wrap.append(caption, ctl)
    return wrap
  }

  // 任务参数：Markdown 渲染预览（显示解析后的真实值），点击弹出编辑框
  const taskField = (() => {
    const wrap = document.createElement('div')
    const caption = document.createElement('div')
    caption.style.cssText = 'font-size:9px;margin-bottom:2px;word-break:break-all;line-height:1.4'
    const preview = document.createElement('div')
    preview.style.cssText = [
      'background:rgba(99,102,241,0.08)', 'border:1px solid rgba(99,102,241,0.25)',
      'border-radius:6px', 'padding:5px 8px', 'font-size:10px', 'cursor:pointer',
      'max-height:66px', 'overflow:hidden', 'min-height:22px', 'box-sizing:border-box',
    ].join(';')
    preview.onclick = () => openTaskEditor()
    const sync = () => {
      const c = captionOf('task', '任务')
      caption.textContent = c.text + (editable() ? editHint() : '（只读）')
      caption.style.color = c.color
      preview.style.opacity = editable() ? '1' : '0.85'
      preview.title = editable() ? '点击查看/编辑任务（Markdown 预览，点击弹窗编辑）' : '点击查看任务详情'
      preview.textContent = ''
      const val = paramValue('task')
      if (val.trim()) {
        preview.append(renderMarkdown(val))
      } else {
        const ph = document.createElement('span')
        ph.style.cssText = 'color:rgba(165,180,252,0.45);font-style:italic'
        ph.textContent = editable() ? '点击填写任务描述（支持 Markdown）…' : '（未设置任务）'
        preview.append(ph)
      }
    }
    sync()
    refreshers.push(sync)
    wrap.append(caption, preview)
    return wrap
  })()

  // 任务编辑弹窗：编辑态为 textarea（原始绑定串），回放态为完整 Markdown 只读视图
  function openTaskEditor() {
    if (taskModalEl) return
    const canEdit = editable()

    const overlay = document.createElement('div')
    overlay.style.cssText = [
      'position:fixed', 'inset:0', 'background:rgba(0,0,0,0.65)', 'z-index:10000',
      'display:flex', 'align-items:center', 'justify-content:center',
    ].join(';')
    const close = () => { taskModalEl = null; overlay.remove() }
    overlay.onclick = (e) => { if (e.target === overlay) close() }

    const dialog = document.createElement('div')
    dialog.style.cssText = [
      'width:min(680px,92vw)', 'max-height:min(560px,86vh)', 'background:#0f172a',
      'border:1px solid var(--nw-border, rgba(255,255,255,0.12))', 'border-radius:14px',
      'display:flex', 'flex-direction:column', 'overflow:hidden',
      'font-family:system-ui,sans-serif', 'color:var(--nw-text, rgba(255,255,255,0.85))', 'font-size:12px',
      'box-shadow:0 20px 60px rgba(0,0,0,0.5)',
    ].join(';')

    const head = document.createElement('div')
    head.style.cssText = [
      'padding:10px 14px', 'border-bottom:1px solid var(--nw-border, rgba(255,255,255,0.08))',
      'display:flex', 'align-items:center', 'gap:8px', 'flex-shrink:0',
    ].join(';')
    const title = document.createElement('strong')
    title.textContent = canEdit ? '编辑任务' : '任务详情'
    title.style.fontSize = '13px'
    const srcCap = document.createElement('span')
    srcCap.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.4));font-size:10px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap'
    srcCap.textContent = captionOf('task', '任务').text
    const closeBtn = document.createElement('button')
    closeBtn.textContent = '✕'
    closeBtn.style.cssText = btnStyle('transparent') + ';font-size:14px'
    closeBtn.onclick = close
    head.append(title, srcCap, closeBtn)

    const body = document.createElement('div')
    body.style.cssText = 'flex:1;overflow-y:auto;padding:12px 14px'

    const foot = document.createElement('div')
    foot.style.cssText = [
      'padding:9px 14px', 'border-top:1px solid var(--nw-border, rgba(255,255,255,0.08))',
      'display:flex', 'align-items:center', 'gap:8px', 'flex-shrink:0',
    ].join(';')
    const hint = document.createElement('span')
    hint.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.35));font-size:10px;flex:1;line-height:1.5'

    if (canEdit) {
      const ta = document.createElement('textarea')
      ta.value = rawParam('task')
      ta.rows = 12
      ta.spellcheck = false
      ta.placeholder = '任务描述（支持 Markdown）…\n参数绑定：{{ Param.xxx }} 或 {{ 节点.字段 }}'
      ta.style.cssText = [
        'width:100%', 'box-sizing:border-box', 'background:var(--nw-input-bg, rgba(255,255,255,0.06))',
        'border:1px solid var(--nw-input-border, rgba(255,255,255,0.15))', 'border-radius:8px',
        'color:var(--nw-text-strong, rgba(255,255,255,0.9))', 'font-size:12px', 'padding:8px 10px',
        'resize:vertical', 'outline:none', 'font-family:ui-monospace,Menlo,monospace',
        'line-height:1.6', 'min-height:200px',
      ].join(';')
      body.append(ta)
      hint.textContent = '支持 Markdown；输入 {{ Param.xxx }} 绑定流水线参数' + editHint()
      const saveBtn = document.createElement('button')
      saveBtn.textContent = '保存'
      saveBtn.style.cssText = btnStyle('#2563eb')
      saveBtn.onclick = () => { setParam('task', ta.value); close() }
      const cancelBtn = document.createElement('button')
      cancelBtn.textContent = '取消'
      cancelBtn.style.cssText = btnStyle('#1e293b')
      cancelBtn.onclick = close
      foot.append(hint, cancelBtn, saveBtn)
      setTimeout(() => ta.focus(), 0)
    } else {
      const view = document.createElement('div')
      const val = paramValue('task')
      if (val.trim()) view.append(renderMarkdown(val))
      else {
        view.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.35))'
        view.textContent = '（未设置任务）'
      }
      body.append(view)
      const closeBtn2 = document.createElement('button')
      closeBtn2.textContent = '关闭'
      closeBtn2.style.cssText = btnStyle('#1e293b')
      closeBtn2.onclick = close
      foot.append(hint, closeBtn2)
    }

    dialog.append(head, body, foot)
    overlay.append(dialog)
    document.body.append(overlay)
    taskModalEl = overlay
  }

  const paramsBox = document.createElement('div')
  paramsBox.style.cssText = 'display:flex;flex-direction:column;gap:5px'
  paramsBox.append(
    paramField('workdir', '工作目录'),
    paramField('model', '模型', { hint: '留空用 pi 默认模型' }),
    taskField,
  )

  /* ------- 运行时信息（分支/会话，有数据才显示） ------- */

  const infoBox = document.createElement('div')
  infoBox.style.cssText = 'color:var(--nw-text-dim, rgba(255,255,255,0.5));display:flex;flex-direction:column;gap:1px'

  const branchLine = document.createElement('div')
  // 🧠 实际模型行（B）：始终显示——显式指定 / pi 默认 · 实际值 / 待上报占位
  const modelLine = document.createElement('div')
  modelLine.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap'
  const sessionLine = document.createElement('div')
  sessionLine.style.cssText = 'display:flex;align-items:center;gap:4px'
  const sessionText = document.createElement('span')
  sessionText.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap'
  const copyBtn = document.createElement('button')
  copyBtn.textContent = '复制恢复命令'
  copyBtn.title = '复制 pi 终端恢复会话命令'
  copyBtn.style.cssText = [
    'background:var(--nw-btn-bg, rgba(255,255,255,0.08))', 'border:none', 'border-radius:4px',
    'color:var(--nw-text-dim, rgba(255,255,255,0.6))', 'font-size:9px', 'padding:1px 5px',
    'cursor:pointer', 'flex-shrink:0',
  ].join(';')
  copyBtn.onclick = (e) => {
    e.stopPropagation()
    const cmd = resumeCommand()
    if (!cmd) return
    navigator.clipboard?.writeText(cmd)
    copyBtn.textContent = '已复制'
    setTimeout(() => { copyBtn.textContent = '复制恢复命令' }, 1500)
  }
  sessionLine.append(sessionText, copyBtn)

  infoBox.append(branchLine, modelLine, sessionLine)

  /* ------- 迷你聊天预览（最近 4 条，点击打开对话窗口） ------- */

  const mini = document.createElement('div')
  mini.style.cssText = [
    'background:var(--nw-surface, rgba(255,255,255,0.05))', 'border:1px solid var(--nw-border, rgba(255,255,255,0.08))',
    'border-radius:8px', 'padding:6px', 'cursor:pointer', 'flex:1',
    'overflow:hidden', 'min-height:60px', 'display:flex', 'flex-direction:column', 'gap:4px',
  ].join(';')
  const miniMsgs = document.createElement('div')
  miniMsgs.style.cssText = 'flex:1;overflow:hidden;display:flex;flex-direction:column;gap:4px;justify-content:flex-end'
  const miniHint = document.createElement('div')
  miniHint.style.cssText = 'text-align:center;color:var(--nw-text-faint, rgba(255,255,255,0.3));font-size:9px;flex-shrink:0'
  miniHint.textContent = '💬 点击打开对话窗口'
  mini.append(miniMsgs, miniHint)
  mini.onclick = () => openModal()

  // 结论区（卡片最顶部直显，有结论才出现；高度不限，节点高度自适应）
  const conclBox = document.createElement('div')
  conclBox.style.cssText = [
    'background:rgba(52,211,153,0.07)', 'border:1px solid rgba(52,211,153,0.25)',
    'border-radius:8px', 'padding:5px 8px', 'display:none', 'flex-direction:column', 'gap:2px',
    'flex-shrink:0',
  ].join(';')
  const conclTag = document.createElement('div')
  conclTag.style.cssText = 'color:rgba(52,211,153,0.85);font-size:9px;flex-shrink:0'
  conclTag.textContent = '📋 结论'
  const conclBody = document.createElement('div')
  conclBody.style.cssText = 'font-size:10px;line-height:1.5'
  conclBox.append(conclTag, conclBody)

  // 技能与 MCP 工具徽章行（有数据才显示）
  const chipsLine = document.createElement('div')
  chipsLine.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px'

  const statsLine = document.createElement('div')
  statsLine.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.3));font-size:10px'

  el.append(header, conclBox, paramsBox, infoBox, mini, chipsLine, statsLine)

  /* ---------------- 数据源 ---------------- */

  function resumeCommand() {
    if (live && live.resume_command) return live.resume_command
    return (cur.outputs && cur.outputs.resume_command) || ''
  }

  // 回放态降级提示用：完整对话记录的落盘路径（1.4.0 起 outputs 不再有 transcript，
 // 实时聊天流仅运行期可见；桥离线后只能指路给文件）
  function transcriptRecordPath() {
    const o = cur.outputs || {}
    return String(o.transcript_file || o.session_dir || '')
  }

  // 回放态降级提示（方案 A）：不再显示空聊天流，改为一条明确提示 +
  // 落盘路径（等宽、可选中复制、过长省略；title 悬停看全文）。
  // 1.5.0：拉取失败时横幅附上具体原因（不静默失败）+ 「重试」按钮。
  function transcriptNotice() {
    const st = replayState()
    const wrap = document.createElement('div')
    wrap.style.cssText = 'text-align:center;margin-top:40px;font-size:12px;color:var(--nw-text-faint, rgba(255,255,255,0.35));padding:0 18px'
    const line = document.createElement('div')
    line.textContent = st === 'ok'
      ? '💬 本次运行的对话记录为空；完整记录：'
      : '💬 实时对话仅运行期可见；完整记录：'
    wrap.append(line)
    const path = transcriptRecordPath()
    const p = document.createElement('div')
    p.style.cssText = [
      'margin-top:6px', 'font-family:ui-monospace,Menlo,monospace', 'font-size:11px',
      'color:var(--nw-text-dim, rgba(255,255,255,0.55))', 'user-select:all', 'cursor:text',
      'overflow:hidden', 'text-overflow:ellipsis', 'white-space:nowrap',
    ].join(';')
    if (path) {
      p.textContent = path
      p.title = path
    } else {
      p.style.fontStyle = 'italic'
      p.textContent = '（本次运行未落盘：写盘失败或无会话记录）'
    }
    wrap.append(p)
    // 拉取失败原因 + 手动重试（403=白名单外 / 404=文件不存在 / 解析失败 / 离线）
    const e = replayEntry()
    if (st === 'error' && e && e.error) {
      const why = document.createElement('div')
      why.style.cssText = 'margin-top:10px;font-size:11px;line-height:1.5;color:rgba(251,113,133,0.9);padding:0 6px'
      why.textContent = `⚠️ 历史对话读取失败：${e.error}`
      const retry = document.createElement('button')
      retry.textContent = '重试'
      retry.style.cssText = btnStyle('transparent') + ';margin-top:8px'
      retry.onclick = (ev) => { ev.stopPropagation(); replayRetry() }
      wrap.append(why, retry)
    }
    return wrap
  }

  // 回放态拉取中占位提示
  function replayLoadingNotice() {
    const wrap = document.createElement('div')
    wrap.style.cssText = 'text-align:center;margin-top:40px;font-size:12px;color:var(--nw-text-faint, rgba(255,255,255,0.35))'
    wrap.textContent = '⏳ 加载历史对话…'
    return wrap
  }

  /* ---------------- 回放态 transcript 按需拉取（1.5.0） ----------------
   * 1.4.0 把 transcript 移出 outputs 后，回放态（桥已退出）看不到对话。这里在回放态用
   * 同源 `GET /api/v1/media/file?path=<transcript_file>` 直读落盘文件——浏览器自动带
   * flowx_token cookie，**不加** Authorization 头（探查实证该端点接受 cookie，且属宽松
   * 限流档）。数据源优先级：
   *   1) bridge && liveMessages      运行期实时流（行为零变化）
   *   2) props.media.transcript      Studio 媒体通道物化版（探查方案 A 的兼容位）
   *   3) outputs.transcript_file     /media/file 白名单直读（本版实现）
   *   4) transcriptNotice()          现有降级提示（1.5.0 起附失败原因）
   */

  // 回放态判定：节点不在 running，且没有运行期累积的实时消息
  function isReplayMode() {
    return cur.status !== 'running' && !(bridge && liveMessages.length)
  }

  // 回放态 transcript 读取地址；空串 = 没有可用数据源
  function replayUrl() {
    const mediaUrl = String((cur.media && cur.media.transcript) || '')
    if (mediaUrl) return mediaUrl
    const file = String(((cur.outputs || {}).transcript_file) || '').trim()
    if (!file) return ''
    return REPLAY_MEDIA_URL + encodeURIComponent(file)
  }

  function replayKey() {
    const url = replayUrl()
    if (!url) return ''
    const execId = (cur.execution && cur.execution.id) || ''
    return `${execId}|${cur.nodeId || ''}|${url}`
  }

  function replayEntry() {
    const key = replayKey()
    return key ? (replayCache.get(key) || null) : null
  }

  function replayState() {
    if (!replayUrl()) return 'idle'
    const e = replayEntry()
    return (e && e.state) || 'idle'
  }

  function replayTotal() {
    const e = replayEntry()
    return e && e.state === 'ok' ? e.messages.length : null
  }

  // HTTP 状态码 → 用户可读原因（不静默失败）
  function replayHttpError(status) {
    if (status === 403) return 'HTTP 403 · 该目录不在 Studio 媒体白名单内，无法直读'
    if (status === 404) return 'HTTP 404 · 记录文件不存在（可能已清理或未落盘）'
    if (status === 401) return 'HTTP 401 · 未通过 Studio 认证（请刷新页面重新登录）'
    if (status === 429) return 'HTTP 429 · 请求过于频繁，请稍后重试'
    return `HTTP ${status} · Studio 媒体接口返回异常`
  }

  // 写入缓存条目并刷新卡片 / 弹窗（卸载后不再碰 DOM）
  function markReplay(key, entry) {
    replayCache.set(key, entry)
    if (destroyed) return
    render()
    renderModalMeta()
    renderModalMessages()
  }

  // 拉取一次（force=true 用于「重试」按钮）
  async function loadReplay(force) {
    if (destroyed || !isReplayMode()) return
    const key = replayKey()
    if (!key) return
    const hit = replayCache.get(key)
    // 已加载 / 加载中 / 已失败 → 直接复用缓存（失败不自动重试，避免每次重渲都打一次 403）
    if (hit && !force) return
    const url = replayUrl()
    replayCache.set(key, { key, messages: [], state: 'loading', error: '' })
    render()
    renderModalMessages()
    let resp
    try {
      resp = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json, */*' } })
    } catch (e) {
      const msg = (e && e.message) ? e.message : '网络不可达'
      markReplay(key, { key, messages: [], state: 'error', error: `无法连接 Studio（${msg}）` })
      return
    }
    if (!resp.ok) {
      markReplay(key, { key, messages: [], state: 'error', error: replayHttpError(resp.status) })
      return
    }
    let data
    try {
      data = await resp.json()
    } catch {
      markReplay(key, { key, messages: [], state: 'error', error: '返回内容不是合法 JSON（文件可能损坏）' })
      return
    }
    if (!Array.isArray(data)) {
      markReplay(key, { key, messages: [], state: 'error', error: '返回内容不是对话数组（transcript 格式不符）' })
      return
    }
    const msgs = data.filter((m) => m && typeof m === 'object')
    markReplay(key, { key, messages: msgs, state: 'ok', error: '' })
  }

  // 手动重试：丢弃失败缓存后重拉
  function replayRetry() {
    const key = replayKey()
    if (key) replayCache.delete(key)
    loadReplay(true)
  }

  function messages() {
    // 数据源优先级：运行期桥消息 > 回放态拉取的 transcript > 空（降级提示接管）
    if (bridge && liveMessages.length) return liveMessages
    const e = replayEntry()
    if (e && e.state === 'ok' && e.messages.length) return e.messages
    return []
  }

  // 空助手条目判定：text 为空/空白 且 tools 为空/缺失——pi 在 API 报错时（如
  // 429 配额耗尽）会产出这种无内容 assistant 条目，渲染成空白气泡毫无信息量，
  // 聊天弹窗与迷你预览统一跳过。
  function isEmptyAssistant(m) {
    return m.role === 'assistant'
      && !String(m.text || '').trim()
      && !(Array.isArray(m.tools) && m.tools.length)
  }

  // 错误回合判定（错误可见性）：运行期用桥上报的 live.error（State.error，覆盖
  // pi 回合失败 / 崩溃 / 超时），回放态用 outputs.status + conclusion 前缀。
  // 返回 { has, text }；text 为可直接展示的摘要（例：pi 回合失败: 429 …）。
  function errorInfo() {
    const liveErr = (live && live.error) ? String(live.error).trim() : ''
    if (liveErr) return { has: true, text: liveErr }
    const o = cur.outputs || {}
    const st = String(o.status || '').toLowerCase()
    if (st !== 'error' && st !== 'timeout' && st !== 'failed') return { has: false, text: '' }
    const concl = String(o.conclusion || o.summary || '').trim()
    const PREFIX = 'pi 回合失败:'
    if (concl.startsWith(PREFIX)) {
      const summary = concl.slice(PREFIX.length).trim().split('\n')[0].trim()
      return { has: true, text: summary ? `${PREFIX} ${summary}` : 'pi 回合失败' }
    }
    return { has: true, text: 'pi 回合失败' }
  }

  // 错误提示条：红色调单行可折行，渲染在聊天弹窗消息列表顶部
  function errorBanner(text) {
    const bar = document.createElement('div')
    bar.style.cssText = [
      'background:rgba(251,113,133,0.12)',
      'border:1px solid rgba(251,113,133,0.4)',
      'border-left:3px solid var(--status-error, #fb7185)',
      'border-radius:6px',
      'padding:6px 10px',
      'font-size:11px',
      'line-height:1.5',
      'word-break:break-word',
      'white-space:pre-wrap',
      'color:var(--status-error, #fb7185)',
      'flex-shrink:0',
    ].join(';')
    bar.textContent = `⚠️ ${text}`
    return bar
  }

  function info() {
    const o = cur.outputs || {}
    return {
      workdir: (live && live.workdir) || o.workdir || paramValue('workdir') || '—',
      branch: (live && live.branch) || o.branch || '',
      sessionId: (live && live.session_id) || o.session_id || '',
      task: (live && live.task) || o.summary || paramValue('task') || '',
      turns: live ? live.turns : (o.turns || '0'),
      toolCalls: live ? live.tool_calls : (o.tool_calls || '0'),
      // 回放态：1.5.0 起拉到 transcript 文件即可报条数，拉不到仍为 null
      total: live ? live.total : replayTotal(),
    }
  }

  // 实际模型展示（B）：live（桥）> outputs.model（回放）> 参数原值 > 待上报占位。
  // 参数留空时 pi 用自己的默认解析（get_state 的 data.model 上报），标「pi 默认 ·」前缀。
  function modelDisplay() {
    const requested = (paramValue('model') || '').trim()
    const actual = ((live && live.model_actual) || '').trim()
    const outModel = String(((cur.outputs || {}).model) || '').trim()
    const name = (live && live.model_name) || ''
    if (actual) {
      return { text: requested ? actual : `pi 默认 · ${actual}`, title: name || actual }
    }
    if (outModel) {
      return { text: requested ? outModel : `pi 默认 · ${outModel}`, title: outModel }
    }
    if (requested) return { text: requested, title: '' }
    if (cur.status === 'running') return { text: '模型待上报…', title: '' }
    const hasExec = !!(cur.execution && cur.execution.id)
    return { text: hasExec ? '（历史执行未记录模型）' : 'pi 默认 · 运行后显示实际值', title: '' }
  }

  function rawParam(name) {
    const v = (cur.params || {})[name]
    return typeof v === 'string' ? v : ''
  }

  // 参数显示值解析：优先用 props.paramSources 还原绑定来源的真实值，
  // 避免把 {{ Param.xxx }} 原始模板串直接展示给用户；
  //   workflow → 流水线参数当前值（paramValue，随参数面板实时更新）
  //   node     → 上游节点运行时输出（runtimeValue，执行中/回放时下发）
  //   literal / 无 paramSources → 回退原始绑定串
  function paramValue(name) {
    const raw = rawParam(name)
    const src = (cur.paramSources || {})[name]
    if (src && src.kind === 'workflow') {
      return src.paramValue !== undefined ? String(src.paramValue) : raw
    }
    if (src && src.kind === 'node') {
      return src.runtimeValue !== undefined ? String(src.runtimeValue) : raw
    }
    return raw
  }


  /* ---------------- 桥发现与轮询 ---------------- */

  async function discover() {
    if (destroyed || bridge || discoveringBusy) return
    if (!cur.execution || !cur.execution.id) return
    discoveringBusy = true
    try {
      const r = await fetch(
        `/api/v1/executions/${cur.execution.id}/logs?node_id=${encodeURIComponent(cur.nodeId)}&limit=200`,
        { headers: { Accept: 'application/json' } },
      )
      const j = await r.json()
      const items = (j.data && j.data.items) || []
      for (const item of items) {
        const m = (item.message || '') + '\n' + (item.output || '')
        const hit = m.match(BRIDGE_RE)
        if (hit) {
          const u = new URL(hit[1])
          // 桥与 Studio server 同机：用当前页面主机名替换，兼容局域网访问
          u.hostname = location.hostname
          bridge = { url: u.origin, token: hit[2] }
          startPolling()
          break
        }
      }
    } catch {
      /* 下轮重试 */
    } finally {
      discoveringBusy = false
    }
  }
  let discoveringBusy = false

  function startPolling() {
    if (pollTimer || destroyed) return
    pollTimer = setInterval(pollState, 1500)
    pollState()
  }

  async function pollState() {
    if (destroyed || !bridge) return
    try {
      const r = await fetch(`${bridge.url}/state?since=${lastMsgIndex}`, {
        headers: { 'X-Vibe-Token': bridge.token },
      })
      if (!r.ok) return
      const s = await r.json()
      live = s
      for (const m of s.messages || []) {
        if (m.i >= lastMsgIndex) {
          liveMessages.push(m)
          lastMsgIndex = m.i + 1
        }
      }
      if (s.dropped > 0 && liveMessages.length && liveMessages[0].i < s.dropped) {
        liveMessages = liveMessages.filter((m) => m.i >= s.dropped)
      }
      render()
      renderModalMeta()
      renderModalMessages()
      // 节点结束后桥会退出；停止轮询由 status 变化驱动
      if (s.finished || s.error) {
        setTimeout(() => { /* 等 props 状态翻转后自然停止 */ }, 0)
      }
    } catch {
      // 桥不可达（节点已结束）→ 停止轮询，保持只读
      stopPolling()
    }
  }

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  }

  /* ---------------- 卡片渲染 ---------------- */

  function render() {
    const meta = STATUS_META[cur.status] || STATUS_META.idle
    // 红绿灯：failed→红 / running→黄 / success→绿 / 其余全灰
    const lit = cur.status === 'failed' ? 'red'
      : cur.status === 'running' ? 'yellow'
      : cur.status === 'success' ? 'green' : null
    for (const l of lightEls) {
      const on = l.key === lit
      l.style.background = on ? l.color : LIGHT_OFF
      l.style.boxShadow = on ? `0 0 6px ${l.color}` : 'none'
      l.style.animation = ''
    }
    statusLabel.textContent = meta.label

    // 参数控件同步（来源标注/禁用态/未聚焦时刷新值）
    for (const f of refreshers) f()

    // 运行时信息：有数据才显示（🧠 模型行除外——始终显示）
    const i = info()
    branchLine.style.display = i.branch ? '' : 'none'
    if (i.branch) branchLine.textContent = `🌿 ${i.branch}`
    const md = modelDisplay()
    modelLine.textContent = `🧠 ${md.text}`
    modelLine.title = md.title || ''
    const cmd = resumeCommand()
    sessionLine.style.display = i.sessionId || cmd ? '' : 'none'
    sessionText.textContent = i.sessionId ? `🔑 ${i.sessionId.slice(0, 8)}…` : '🔑 —'
    sessionText.title = i.sessionId
    copyBtn.style.display = cmd ? '' : 'none'

    renderMini()
    renderConclusion()
    renderChips()

    // 回放态无 transcript 输出，拿不到消息条数：只报工具调用/轮数
    const totalPart = i.total != null ? `${i.total} 条消息 · ` : ''
    statsLine.textContent = `${totalPart}${i.toolCalls} 次工具调用${i.turns ? ` · ${i.turns} 轮` : ''}`
  }

  /* ---------------- 技能与工具统计徽章 ---------------- */

  function toolStats() {
    if (live && live.tool_stats) return live.tool_stats
    try {
      return JSON.parse((cur.outputs && cur.outputs.tool_stats) || '{}')
    } catch {
      return {}
    }
  }

  function conclusionText() {
    if (live && live.conclusion) return live.conclusion
    const o = cur.outputs || {}
    return o.conclusion || o.summary || ''
  }

  function chip(text, color, title) {
    const c = document.createElement('span')
    c.style.cssText = [
      `background:${color}`, 'border-radius:5px', 'padding:1px 6px', 'font-size:9px',
      'color:var(--nw-text, rgba(255,255,255,0.85))', 'white-space:nowrap', 'flex-shrink:0',
    ].join(';')
    c.textContent = text
    if (title) c.title = title
    return c
  }

  // 把统计组填进容器：skills 🎓 / mcp 🔌 / builtin 🛠（showBuiltin=false 时内置只出计数行）
  function fillChips(container, ts, { showBuiltin = true } = {}) {
    const skills = ts.skills || {}
    const mcp = ts.mcp || {}
    const builtin = ts.builtin || {}
    for (const [name, n] of Object.entries(skills)) {
      container.append(chip(`🎓 ${name}${n > 1 ? ` ×${n}` : ''}`, 'rgba(168,85,247,0.3)', 'Skill'))
    }
    for (const [name, n] of Object.entries(mcp)) {
      container.append(chip(`🔌 ${name}${n > 1 ? ` ×${n}` : ''}`, 'rgba(34,211,238,0.25)', 'MCP/扩展工具'))
    }
    if (showBuiltin) {
      for (const [name, n] of Object.entries(builtin)) {
        container.append(chip(`🛠 ${name}${n > 1 ? ` ×${n}` : ''}`, 'var(--nw-btn-bg, rgba(255,255,255,0.08))', '内置工具'))
      }
    }
  }

  function renderConclusion() {
    const text = conclusionText()
    conclBox.style.display = text ? 'flex' : 'none'
    if (!text) return
    conclBody.textContent = ''
    conclBody.append(renderMarkdown(text))
  }

  function renderChips() {
    if (!chipsLine) return
    chipsLine.textContent = ''
    const ts = toolStats()
    const has = Object.keys(ts.skills || {}).length + Object.keys(ts.mcp || {}).length
    chipsLine.style.display = has ? '' : 'none'
    if (!has) return
    fillChips(chipsLine, ts, { showBuiltin: false })
  }

  /* ---------------- 迷你聊天预览（最近 4 条，微缩气泡） ---------------- */

  const MINI_BUBBLE_BASE = [
    'border-radius:8px', 'padding:3px 7px', 'max-width:88%', 'font-size:10px',
    'line-height:1.45', 'word-break:break-word', 'white-space:pre-wrap',
    'display:-webkit-box', '-webkit-line-clamp:2', '-webkit-box-orient:vertical', 'overflow:hidden',
  ].join(';')

  function miniBubble(text, align, bg) {
    const row = document.createElement('div')
    row.style.cssText = `display:flex;justify-content:${align}`
    const b = document.createElement('div')
    b.style.cssText = MINI_BUBBLE_BASE + `;background:${bg}`
    b.textContent = text
    row.append(b)
    return row
  }

  function renderMini() {
    miniMsgs.textContent = ''
    const msgs = messages()
    const recent = msgs.slice(-4)
    if (!recent.length) {
      const empty = document.createElement('div')
      empty.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.3));text-align:center;font-size:10px;margin:auto'
      if (cur.status === 'running') {
        empty.textContent = '等待 pi 响应…'
      } else if (replayState() === 'loading') {
        // 1.5.0：回放态正在拉 transcript 文件
        empty.textContent = '⏳ 加载历史对话…'
      } else if (replayState() === 'ok') {
        empty.textContent = '💬 对话记录为空'
      } else {
        // 回放态降级（1.4.0）：桥已退出且 outputs 无 transcript，不再显示空聊天流
        empty.textContent = '💬 实时对话仅运行期可见'
      }
      miniMsgs.append(empty)
    }
    // 提示行：回放态无消息时改显落盘路径（等宽、过长省略、title 全文）；
    // 选中路径不触发打开弹窗（stopPropagation），否则维持「点击打开对话窗口」
    const recordPath = (!recent.length && cur.status !== 'running' && !bridge)
      ? transcriptRecordPath() : ''
    miniHint.textContent = recordPath || '💬 点击打开对话窗口'
    miniHint.title = recordPath || '点击打开对话窗口'
    miniHint.style.fontFamily = recordPath ? 'ui-monospace,Menlo,monospace' : ''
    miniHint.style.overflow = 'hidden'
    miniHint.style.textOverflow = 'ellipsis'
    miniHint.style.whiteSpace = 'nowrap'
    miniHint.onclick = recordPath ? (e) => e.stopPropagation() : null
    for (const m of recent) {
      if (isEmptyAssistant(m)) continue
      if (m.role === 'user') {
        miniMsgs.append(miniBubble(m.text || '', 'flex-end', 'rgba(37,99,235,0.35)'))
      } else if (m.role === 'assistant') {
        const toolNames = (m.tools || []).map((t) => `🔧${t.name}`).join(' ')
        const text = (m.text || '') + (toolNames ? `${m.text ? '\n' : ''}${toolNames}` : '')
        miniMsgs.append(miniBubble(text, 'flex-start', 'var(--nw-btn-bg, rgba(255,255,255,0.07))'))
      } else if (m.role === 'tool') {
        miniMsgs.append(miniBubble(`${m.isError ? '✗' : '✓'} ${m.name || 'tool'}`, 'flex-start', 'var(--nw-surface, rgba(255,255,255,0.04))'))
      }
      // 其余 role（system 等）在预览中忽略
    }

    // 实时指示：思考中
    if (live && live.busy) {
      const b = document.createElement('div')
      b.style.cssText = 'color:rgba(250,204,21,0.7);font-size:9px;padding-left:2px'
      b.textContent = '⏳ pi 正在思考 / 执行…'
      miniMsgs.append(b)
    }
  }

  /* ---------------- 聊天弹窗 ---------------- */

  function openModal() {
    if (modalEl) return

    const overlay = document.createElement('div')
    overlay.style.cssText = [
      'position:fixed', 'inset:0', 'background:rgba(0,0,0,0.6)', 'z-index:9999',
      'display:flex', 'align-items:center', 'justify-content:center',
    ].join(';')
    overlay.onclick = (e) => { if (e.target === overlay) closeModal() }

    const dialog = document.createElement('div')
    dialog.style.cssText = [
      'width:min(760px,92vw)', 'height:min(600px,86vh)', 'background:#0f172a',
      'border:1px solid var(--nw-border, rgba(255,255,255,0.12))', 'border-radius:14px',
      'display:flex', 'flex-direction:column', 'overflow:hidden',
      'font-family:system-ui,sans-serif', 'color:var(--nw-text, rgba(255,255,255,0.85))',
      'box-shadow:0 20px 60px rgba(0,0,0,0.5)',
    ].join(';')

    // 头部
    const head = document.createElement('div')
    head.style.cssText = [
      'padding:10px 14px', 'border-bottom:1px solid var(--nw-border, rgba(255,255,255,0.08))',
      'display:flex', 'align-items:center', 'gap:8px', 'flex-shrink:0',
    ].join(';')
    const headDot = document.createElement('span')
    const m = STATUS_META[cur.status] || STATUS_META.idle
    headDot.style.cssText = `width:9px;height:9px;border-radius:50%;background:${m.color}`
    const headTitle = document.createElement('strong')
    headTitle.textContent = 'Vibe Coding 执行详情'
    headTitle.style.fontSize = '13px'
    const headInfo = document.createElement('span')
    headInfo.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.4));font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1'
    const i0 = info()
    headInfo.textContent = `${i0.workdir}${i0.branch ? ' · ' + i0.branch : ''}${i0.sessionId ? ' · ' + i0.sessionId.slice(0, 8) + '…' : ''}`
    headInfo.title = `${i0.workdir} ${i0.sessionId}`
    const copyBtn2 = document.createElement('button')
    copyBtn2.textContent = '复制终端恢复命令'
    copyBtn2.style.cssText = btnStyle('#1e293b')
    copyBtn2.onclick = () => {
      const cmd = resumeCommand()
      if (!cmd) return
      navigator.clipboard?.writeText(cmd)
      copyBtn2.textContent = '已复制'
      setTimeout(() => { copyBtn2.textContent = '复制终端恢复命令' }, 1500)
    }
    const closeBtn = document.createElement('button')
    closeBtn.textContent = '✕'
    closeBtn.style.cssText = btnStyle('transparent') + ';font-size:14px'
    closeBtn.onclick = closeModal
    head.append(headDot, headTitle, headInfo, copyBtn2, closeBtn)

    // 结论 + 技能与工具统计面板
    modalMetaEl = document.createElement('div')
    modalMetaEl.style.cssText = [
      'border-bottom:1px solid var(--nw-border, rgba(255,255,255,0.08))', 'padding:10px 14px',
      'display:flex', 'flex-direction:column', 'gap:8px', 'flex-shrink:0',
      'max-height:220px', 'overflow-y:auto',
    ].join(';')

    // 消息列表
    msgListEl = document.createElement('div')
    msgListEl.style.cssText = 'flex:1;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:8px'

    dialog.append(head, modalMetaEl, msgListEl)
    overlay.append(dialog)
    document.body.append(overlay)
    modalEl = overlay

    renderModalMeta()
    renderModalMessages()
    if (bridge) startPolling()
    // 回放态：弹窗打开即确保 transcript 已拉（缓存命中则零请求）
    loadReplay()
  }

  // 技能与工具统计区（每次轮询重渲；结论只在卡片上展示，不进弹窗）
  function renderModalMeta() {
    if (!modalMetaEl) return
    modalMetaEl.textContent = ''

    const ts = toolStats()
    const nStats = Object.keys(ts.skills || {}).length + Object.keys(ts.mcp || {}).length + Object.keys(ts.builtin || {}).length
    if (!nStats) {
      modalMetaEl.style.display = 'none'
      return
    }
    modalMetaEl.style.display = ''

    const sec = document.createElement('div')
    const tag = document.createElement('div')
    tag.style.cssText = 'color:rgba(165,180,252,0.85);font-size:10px;margin-bottom:3px'
    tag.textContent = `🧰 技能与工具（共 ${ts.total || 0} 次调用）`
    const row = document.createElement('div')
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px'
    fillChips(row, ts)
    sec.append(tag, row)
    modalMetaEl.append(sec)
  }

  function btnStyle(bg) {
    return [
      `background:${bg}`, 'border:1px solid var(--nw-border, rgba(255,255,255,0.12))', 'border-radius:6px',
      'color:var(--nw-text, rgba(255,255,255,0.75))', 'font-size:11px', 'padding:4px 10px', 'cursor:pointer',
    ].join(';')
  }

  function closeModal() {
    if (modalEl) { modalEl.remove(); modalEl = null; msgListEl = null; modalMetaEl = null }
  }

  /* ---------------- 工具详情弹窗（聊天流工具行点击打开） ---------------- */

  function fmtDuration(ms) {
    const n = Number(ms)
    if (ms == null || ms === '' || Number.isNaN(n) || n < 0) return null
    return n < 1000 ? `${Math.round(n)}ms` : `${(n / 1000).toFixed(1)}s`
  }

  // 摘要行入参提炼（A1）：JSON 可解析时取主字段（command/path 等），否则原文；60 字截断
  function toolArgsSummary(m) {
    let s = ''
    try {
      const o = JSON.parse(m.args || '')
      if (o && typeof o === 'object') {
        for (const k of ['command', 'path', 'file_path', 'query', 'pattern', 'url']) {
          if (typeof o[k] === 'string' && o[k]) { s = o[k]; break }
        }
      }
    } catch { /* 非 JSON（或入参被截断）→ 用原文 */ }
    if (!s) s = m.args || ''
    s = String(s).replace(/\s+/g, ' ').trim()
    return s.length > 60 ? s.slice(0, 60) + '…' : s
  }

  // 弹窗入参美化：优先 JSON 美化；被截断的 JSON 解析不了就原文展示
  function prettyArgs(raw) {
    const s = String(raw || '')
    if (!s) return ''
    try {
      return JSON.stringify(JSON.parse(s), null, 2)
    } catch {
      return s
    }
  }

  function closeToolDetail() {
    if (toolDetailEsc) { document.removeEventListener('keydown', toolDetailEsc); toolDetailEsc = null }
    if (toolDetailEl) { toolDetailEl.remove(); toolDetailEl = null }
  }

  function openToolDetail(m) {
    if (toolDetailEl) closeToolDetail()  // 单例：点新块先关旧的
    const overlay = document.createElement('div')
    overlay.style.cssText = [
      'position:fixed', 'inset:0', 'background:rgba(0,0,0,0.65)', 'z-index:10001',
      'display:flex', 'align-items:center', 'justify-content:center',
    ].join(';')
    overlay.onclick = (e) => { if (e.target === overlay) closeToolDetail() }

    const dialog = document.createElement('div')
    dialog.style.cssText = [
      'width:min(720px,92vw)', 'max-height:min(600px,86vh)', 'background:#0f172a',
      'border:1px solid var(--nw-border, rgba(255,255,255,0.12))', 'border-radius:14px',
      'display:flex', 'flex-direction:column', 'overflow:hidden',
      'font-family:system-ui,sans-serif', 'color:var(--nw-text, rgba(255,255,255,0.85))',
      'box-shadow:0 20px 60px rgba(0,0,0,0.5)',
    ].join(';')

    // head：状态色点 + 工具名 + 耗时 + ✕
    const head = document.createElement('div')
    head.style.cssText = [
      'padding:10px 14px', 'border-bottom:1px solid var(--nw-border, rgba(255,255,255,0.08))',
      'display:flex', 'align-items:center', 'gap:8px', 'flex-shrink:0',
    ].join(';')
    const dot = document.createElement('span')
    dot.style.cssText = `width:9px;height:9px;border-radius:50%;flex-shrink:0;background:${m.isError ? 'var(--status-error, #fb7185)' : 'var(--status-success, #34d399)'}`
    const title = document.createElement('strong')
    title.textContent = m.name || 'tool'
    title.style.cssText = 'font-size:13px;font-family:ui-monospace,Menlo,monospace'
    const dur = fmtDuration(m.durationMs)
    const durEl = document.createElement('span')
    durEl.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.4));font-size:11px;flex:1;white-space:nowrap'
    durEl.textContent = dur ? `⏱ ${dur}` : '⏱ —'
    const closeBtn = document.createElement('button')
    closeBtn.textContent = '✕'
    closeBtn.style.cssText = btnStyle('transparent') + ';font-size:14px'
    closeBtn.onclick = closeToolDetail
    head.append(dot, title, durEl, closeBtn)

    // body：入参/输出两段纯文本——不走 marked（工具输出是原始日志/文件内容，
    // markdown 会误解析缩进与 # 开头行；旧 details 块同为纯文本，行为一致）
    const body = document.createElement('div')
    body.style.cssText = 'flex:1;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px'
    const section = (label, text, placeholder) => {
      const wrap = document.createElement('div')
      const tag = document.createElement('div')
      tag.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.4));font-size:10px;margin-bottom:3px'
      tag.textContent = label
      const pre = document.createElement('pre')
      pre.style.cssText = [
        'margin:0', 'padding:8px 10px', 'background:var(--nw-media-bg, rgba(0,0,0,0.3))', 'border-radius:7px',
        'font-size:11px', 'white-space:pre-wrap', 'word-break:break-all',
        'color:var(--nw-text-dim, rgba(255,255,255,0.75))', 'font-family:ui-monospace,Menlo,monospace',
      ].join(';')
      if (text) pre.textContent = text
      else {
        pre.style.color = 'var(--nw-text-faint, rgba(255,255,255,0.35))'
        pre.style.fontStyle = 'italic'
        pre.textContent = placeholder
      }
      wrap.append(tag, pre)
      return wrap
    }
    body.append(
      section('入参', prettyArgs(m.args), '（无入参）'),
      section('输出', m.text || '', '（无输出）'),
    )

    // foot：截断说明（入参/输出在 main.py 侧按 MAX_TOOL_ARGS/MAX_TOOL_TEXT 截断）
    const foot = document.createElement('div')
    foot.style.cssText = [
      'padding:8px 14px', 'border-top:1px solid var(--nw-border, rgba(255,255,255,0.08))',
      'color:var(--nw-text-faint, rgba(255,255,255,0.35))', 'font-size:10px', 'flex-shrink:0',
    ].join(';')
    foot.textContent = '内容经截断（入参 ≤1200 / 输出 ≤4000 字符）'

    dialog.append(head, body, foot)
    overlay.append(dialog)
    document.body.append(overlay)
    toolDetailEl = overlay
    toolDetailEsc = (e) => { if (e.key === 'Escape') closeToolDetail() }
    document.addEventListener('keydown', toolDetailEsc)
  }

  function bubble(contentEl, align, bg) {
    const row = document.createElement('div')
    row.style.cssText = `display:flex;justify-content:${align}`
    const b = document.createElement('div')
    b.style.cssText = [
      `background:${bg}`, 'border-radius:10px', 'padding:7px 11px', 'max-width:82%',
      'font-size:12px', 'word-break:break-word', 'line-height:1.55',
    ].join(';')
    b.append(contentEl)
    row.append(b)
    return row
  }

  /* ---------------- Markdown 渲染（marked GFM + DOMPurify） ----------------
   * 完整 GFM：标题/列表（含嵌套、任务列表）/表格/删除线/代码块（带语言标识）/
   * 引用/分隔线/链接/图片/行内代码/粗斜体/自动链接等。
   * breaks: true —— 聊天语境下单换行即 <br>。
   * 安全：marked 输出经 DOMPurify 消毒（script/事件处理器等被剥离）；
   * 链接统一 target=_blank rel=noopener；任务列表 checkbox 强制 disabled。
   * vendor 缺失/解析异常时降级为转义纯文本（pre-wrap）。 */

  function renderMarkdown(text) {
    const root = document.createElement('div')
    root.className = 'vibe-md'
    const raw = String(text == null ? '' : text)
    try {
      if (typeof __vibeMarked === 'undefined' || typeof __vibePurify === 'undefined' || !__vibePurify) {
        throw new Error('markdown vendor 不可用')
      }
      const html = __vibeMarked.parse(raw, { gfm: true, breaks: true })
      const frag = __vibePurify.sanitize(html, {
        RETURN_DOM_FRAGMENT: true,
        ADD_TAGS: ['input'],
        ADD_ATTR: ['type', 'checked', 'disabled', 'target', 'rel'],
      })
      for (const a of frag.querySelectorAll('a')) {
        a.setAttribute('target', '_blank')
        a.setAttribute('rel', 'noopener noreferrer')
      }
      for (const c of frag.querySelectorAll('input[type="checkbox"]')) {
        c.setAttribute('disabled', '')
      }
      root.append(frag)
    } catch {
      root.style.whiteSpace = 'pre-wrap'
      root.textContent = raw
    }
    return root
  }

  function renderModalMessages() {
    if (!msgListEl) return
    const nearBottom = msgListEl.scrollHeight - msgListEl.scrollTop - msgListEl.clientHeight < 80
    msgListEl.textContent = ''

    // 错误可见性：错误回合在消息列表顶部先渲染一条错误提示条，避免用户只看到空白
    const err = errorInfo()
    if (err.has) msgListEl.append(errorBanner(err.text))

    const msgs = messages()
    if (!msgs.length) {
      if (cur.status === 'running') {
        const empty = document.createElement('div')
        empty.style.cssText = 'color:var(--nw-text-faint, rgba(255,255,255,0.3));text-align:center;margin-top:40px;font-size:12px'
        empty.textContent = '暂无对话记录'
        msgListEl.append(empty)
      } else {
        // 回放态降级（1.4.0）：不再显示空聊天流，改为落盘路径提示；
        // 1.5.0：加载中显示进度，拉取失败在提示里附原因
        msgListEl.append(replayState() === 'loading' ? replayLoadingNotice() : transcriptNotice())
      }
    }

    for (const m of msgs) {
      if (isEmptyAssistant(m)) continue
      if (m.role === 'user') {
        msgListEl.append(bubble(renderMarkdown(m.text || ''), 'flex-end', 'rgba(37,99,235,0.35)'))
      } else if (m.role === 'assistant') {
        const wrap = document.createElement('div')
        if (m.text) wrap.append(renderMarkdown(m.text))
        for (const t of m.tools || []) {
          const chip = document.createElement('div')
          chip.style.cssText = [
            'margin-top:5px', 'font-size:10px', 'color:var(--nw-text-dim, rgba(255,255,255,0.5))',
            'background:var(--nw-input-bg, rgba(255,255,255,0.06))', 'border-radius:5px', 'padding:2px 7px',
            'font-family:ui-monospace,monospace', 'overflow:hidden',
            'text-overflow:ellipsis', 'white-space:nowrap',
          ].join(';')
          chip.textContent = `🔧 ${t.name} ${t.args || ''}`
          chip.title = t.args || ''
          wrap.append(chip)
        }
        msgListEl.append(bubble(wrap, 'flex-start', 'var(--nw-btn-bg, rgba(255,255,255,0.07))'))
      } else if (m.role === 'tool') {
        // 工具结果块（A1）：单行可点击摘要 → openToolDetail 弹窗；不再内联 <details>
        // 展开（连续多工具块保持一行密度，列表 gap 8px 不变）
        const line = document.createElement('div')
        line.className = 'vibe-tool-row'
        line.style.cssText = [
          'display:flex', 'align-items:center', 'gap:6px', 'max-width:82%',
          'font-size:11px', 'font-family:ui-monospace,Menlo,monospace',
          `color:${m.isError ? 'var(--status-error, #fb7185)' : 'var(--nw-text-faint, rgba(255,255,255,0.4))'}`,
        ].join(';')
        const icon = document.createElement('span')
        icon.textContent = m.isError ? '✗' : '✓'
        icon.style.flexShrink = '0'
        const nameEl = document.createElement('span')
        nameEl.textContent = m.name || 'tool'
        nameEl.style.flexShrink = '0'
        line.append(icon, nameEl)
        const summary = toolArgsSummary(m)
        if (summary) {
          const sep = document.createElement('span')
          sep.textContent = '·'
          sep.style.flexShrink = '0'
          const argsEl = document.createElement('span')
          argsEl.style.cssText = 'flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--nw-text-dim, rgba(255,255,255,0.55))'
          argsEl.textContent = summary
          line.append(sep, argsEl)
        }
        const dur = fmtDuration(m.durationMs)
        if (dur) {
          const durEl = document.createElement('span')
          durEl.style.cssText = 'flex-shrink:0;color:var(--nw-text-faint, rgba(255,255,255,0.4))'
          durEl.textContent = `⏱ ${dur}`
          line.append(durEl)
        }
        const arrow = document.createElement('span')
        arrow.textContent = '▸'
        arrow.style.cssText = 'flex-shrink:0;opacity:0.7'
        line.append(arrow)
        line.title = '点击查看完整入参与输出'
        line.onclick = () => openToolDetail(m)
        msgListEl.append(line)
      } else {
        const row = document.createElement('div')
        row.style.cssText = 'text-align:center;color:var(--nw-text-faint, rgba(255,255,255,0.35));font-size:10px'
        row.textContent = m.text || ''
        msgListEl.append(row)
      }
    }

    if (live && live.busy) {
      const busyRow = document.createElement('div')
      busyRow.style.cssText = 'color:rgba(250,204,21,0.7);font-size:11px;padding-left:4px'
      busyRow.textContent = '⏳ pi 正在思考 / 执行…'
      msgListEl.append(busyRow)
    }

    if (nearBottom) msgListEl.scrollTop = msgListEl.scrollHeight
  }

  /* ---------------- 主流程 ---------------- */

  function syncRunState() {
    if (destroyed) return
    if (cur.status === 'running' && cur.execution) {
      if (!bridge && !discoverTimer) {
        discover()
        discoverTimer = setInterval(() => {
          if (bridge || cur.status !== 'running') {
            clearInterval(discoverTimer); discoverTimer = null
          } else {
            discover()
          }
        }, 2000)
      }
      if (bridge) startPolling()
    } else {
      // 节点不再 running：桥随之退出，停轮询但保留已累积的消息展示
      if (discoverTimer) { clearInterval(discoverTimer); discoverTimer = null }
      stopPolling()
      // 回放态：按需拉取落盘的 transcript 文件恢复完整对话（同一 key 只拉一次）
      loadReplay()
    }
  }

  render()
  syncRunState()

  return {
    update(next) {
      cur = next || {}
      render()
      renderModalMeta()
      renderModalMessages()
      syncRunState()
    },
    unmount() {
      destroyed = true
      stopPolling()
      if (discoverTimer) clearInterval(discoverTimer)
      closeModal()
      closeToolDetail()
      if (taskModalEl) { taskModalEl.remove(); taskModalEl = null }
      el.textContent = ''
    },
  }
}
