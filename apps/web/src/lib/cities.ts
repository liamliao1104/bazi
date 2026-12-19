/**
 * Web 端离线城市库。
 *
 * 数据来自 `platform/scripts/export_cities.py`，源头是 services/paipan 的 `city_data.py`。
 * 这里只做搜索，不发起任何网络请求 —— 后端没启动时，出生地联想仍然可用。
 */

import cityData from '../data/cities.json'
import type { CityHit } from '../api/types'

interface LocalCity extends CityHit {
  aliases: string[]
}

const CITIES = cityData as LocalCity[]

function normalize(text: string): string {
  return (text ?? '').replace(/\s+/g, '')
}

function toHit(city: LocalCity): CityHit {
  return {
    name: city.name,
    region: city.region,
    longitude: city.longitude,
    latitude: city.latitude,
    timezoneOffset: city.timezoneOffset,
  }
}

/** 按城市名或别名模糊搜索，最多返回 limit 条；与后端的宽松联想口径一致。 */
export function searchLocalCities(keyword: string, limit = 10): CityHit[] {
  const key = normalize(keyword.trim())
  if (!key) return []

  const seen = new Set<string>()
  const hits: CityHit[] = []
  for (const city of CITIES) {
    const name = normalize(city.name)
    const matched =
      name.includes(key) || city.aliases.some((alias) => normalize(alias).includes(key))
    if (!matched || seen.has(city.name)) continue
    seen.add(city.name)
    hits.push(toHit(city))
    if (hits.length >= limit) break
  }
  return hits
}
