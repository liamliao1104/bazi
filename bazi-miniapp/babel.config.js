// Taro 编译配置：React 框架 + TypeScript + Sass（webpack5 编译器）
module.exports = {
  presets: [
    [
      'taro',
      {
        framework: 'react',
        ts: true,
        compiler: 'webpack5',
      },
    ],
  ],
}
