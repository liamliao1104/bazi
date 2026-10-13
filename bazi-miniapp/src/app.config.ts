/**
 * 小程序全局配置。
 *
 * tabBar 图标：Taro 的 `copy` 配置会把 src/assets/tab 下的 PNG 原样拷到
 * dist/assets/tab，故这里的 iconPath 是相对小程序根目录（dist）的路径。
 *
 * 注意 `pages/reading/index` 是**非 tabBar 页**（解读由排盘结果进入，
 * 不做独立入口），因此不在 tabBar.list 里。
 */
export default {
  pages: [
    'pages/index/index',
    'pages/paipan/index',
    'pages/reading/index',
    'pages/mine/index',
  ],
  window: {
    backgroundTextStyle: 'dark',
    backgroundColor: '#16130E',
    navigationBarBackgroundColor: '#16130E',
    navigationBarTitleText: '八字命理',
    navigationBarTextStyle: 'white',
  },
  tabBar: {
    color: '#6E6450',
    selectedColor: '#C9A45C',
    backgroundColor: '#12100B',
    borderStyle: 'black',
    list: [
      {
        pagePath: 'pages/index/index',
        text: '首页',
        iconPath: 'assets/tab/home.png',
        selectedIconPath: 'assets/tab/home-active.png',
      },
      {
        pagePath: 'pages/paipan/index',
        text: '排盘',
        iconPath: 'assets/tab/paipan.png',
        selectedIconPath: 'assets/tab/paipan-active.png',
      },
      {
        pagePath: 'pages/mine/index',
        text: '我的',
        iconPath: 'assets/tab/mine.png',
        selectedIconPath: 'assets/tab/mine-active.png',
      },
    ],
  },
  permission: {},
  usingComponents: {},
}
