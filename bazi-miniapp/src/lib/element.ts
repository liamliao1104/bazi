import type { Element } from '../api/types'

/** 五行顺序（相生顺序），用于稳定渲染顺序，避免依赖对象键顺序 */
export const ELEMENT_ORDER: Element[] = ['金', '木', '水', '火', '土']

/** 五行 -> 样式类名（配色见 app.scss） */
export const ELEMENT_CLASS: Record<Element, string> = {
  金: 'el-metal',
  木: 'el-wood',
  水: 'el-water',
  火: 'el-fire',
  土: 'el-earth',
}

/** 五行 -> 主色（用于条形图与文字着色） */
export const ELEMENT_COLOR: Record<Element, string> = {
  金: '#E5C989',
  木: '#8FAB74',
  水: '#7FA3C4',
  火: '#CD7A64',
  土: '#B99667',
}

/** 天干 -> 五行（API 已返回，这里仅作兜底） */
export const STEM_ELEMENT: Record<string, Element> = {
  甲: '木',
  乙: '木',
  丙: '火',
  丁: '火',
  戊: '土',
  己: '土',
  庚: '金',
  辛: '金',
  壬: '水',
  癸: '水',
}

export function elementClassOf(element: string): string {
  return ELEMENT_CLASS[element as Element] ?? ''
}

export function elementColorOf(element: string): string {
  return ELEMENT_COLOR[element as Element] ?? '#A79C86'
}
