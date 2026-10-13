/**
 * 页脚 —— 与 web 版 Footer 一致的收敛区，措辞保持「传统文化学习参考」定位。
 */

import { Text, View } from '@tarojs/components'

export default function AppFooter() {
  return (
    <View className='app-footer'>
      <View className='brand'>
        <View className='seal'>
          <Text>命</Text>
        </View>
        <Text className='brand-name'>八字命理</Text>
      </View>
      <Text className='footer-tagline'>
        一柱知命，八字观乾坤。以传统子平命理为纲，用现代语言解读生辰八字，让古老的东方智慧照进日常生活。
      </Text>
      <View className='footer-divider' />
      <View className='footer-bottom'>
        <Text>2026 八字命理 · 乾坤学堂 版权所有</Text>
        <Text>本页内容仅供传统文化学习参考，不构成任何决策依据</Text>
      </View>
    </View>
  )
}
