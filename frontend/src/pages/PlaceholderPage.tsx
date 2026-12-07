/** 尚未实现的页面：明确标出属于哪个里程碑，不留空白页。 */
export default function PlaceholderPage({ title, milestone }: { title: string; milestone: string }) {
  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">{milestone}</span>
          <h1 className="page-title">{title}</h1>
        </div>
      </header>
      <div className="blank">
        <p>这一页还没做。</p>
        <p className="empty">计划在 {milestone} 实现。</p>
      </div>
    </>
  )
}
