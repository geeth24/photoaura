export function fmtTime(t: string | null | undefined) {
  const m = t?.match(/^(\d{1,2}):(\d{2})/)
  if (!m) return t ?? ""
  const h = +m[1]
  return `${h % 12 || 12}:${m[2]} ${h < 12 ? "AM" : "PM"}`
}
