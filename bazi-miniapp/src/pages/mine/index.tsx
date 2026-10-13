/**
 * 我的 —— 为登录 / 历史 / 支付预留的收敛页。
 * 本期不接登录与支付：相关入口仅做占位展示，点击给出「即将上线」提示，
 * 后续接入时（wx.login + 支付模块）只需替换各行的点击行为。
 */

import { Text, View } from '@tarojs/components'
import Taro from '@tarojs/taro'
import AppFooter from '../../components/AppFooter'
import './index.scss'

const MENU_ITEMS = [
  { key: 'history', title: '我的排盘记录', note: '登录后自动留存', reserved: true },
  { key: 'pay', title: '会员与完整命书', note: '微信支付 · 预留', reserved: true },
  { key: 'about', title: '关于八字命理', note: '', reserved: false },
]

export default function Mine() {
  const handleLogin = () => {
    Taro.showToast({ title: '登录功能即将上线', icon: 'none' })
  }

  const handleItem = (key: string) => {
    if (key === 'pay') {
      Taro.showToast({ title: '支付功能即将上线，敬请期待', icon: 'none' })
      return
    }
    if (key === 'history') {
      Taro.showToast({ title: '登录后可用，即将上线', icon: 'none' })
      return
    }
    Taro.showModal({
      title: '关于八字命理',
      content:
        '以传统子平命理为纲，提供四柱排盘、五行强弱、神煞空亡与大运流年展示。\n\n本小程序内容仅供传统文化学习参考，不构成任何决策依据。',
      showCancel: false,
      confirmText: '知道了',
      confirmColor: '#C9A45C',
    })
  }

  return (
    <View className='page mine'>
      {/* 用户卡（预留登录） */}
      <View className='pad mine-top'>
        <View className='card mine-user'>
          <View className='mine-avatar'>
            <Text>命</Text>
          </View>
          <View className='mine-user-info'>
            <Text className='mine-user-name'>未登录</Text>
            <Text className='mine-user-desc'>登录后可同步排盘记录（即将上线）</Text>
          </View>
          <View className='mine-login-btn' hoverClass='btn-hover' onClick={handleLogin}>
            <Text>登录</Text>
          </View>
        </View>
      </View>

      {/* 功能列表 */}
      <View className='pad'>
        <View className='card mine-menu'>
          {MENU_ITEMS.map((item, idx) => (
            <View
              key={item.key}
              className={idx === MENU_ITEMS.length - 1 ? 'mine-row mine-row-last' : 'mine-row'}
              hoverClass='mine-row-hover'
              onClick={() => handleItem(item.key)}
            >
              <Text className='mine-row-title'>{item.title}</Text>
              <View className='mine-row-right'>
                {item.note ? <Text className='mine-row-note'>{item.note}</Text> : null}
                <Text className='mine-row-arrow'>›</Text>
              </View>
            </View>
          ))}
        </View>
      </View>

      {/* 免责声明 */}
      <View className='pad'>
        <Text className='mine-disclaimer'>
          排盘数据仅用于本次计算，不作留存；本小程序内容仅供传统文化学习参考，不构成任何决策依据。
        </Text>
      </View>

      <AppFooter />
    </View>
  )
}
