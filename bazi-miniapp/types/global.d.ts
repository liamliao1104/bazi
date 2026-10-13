/// <reference types="@tarojs/taro" />

declare module '*.png'
declare module '*.gif'
declare module '*.jpg'
declare module '*.jpeg'
declare module '*.svg'
declare module '*.css'
declare module '*.scss'
declare module '*.sass'

declare namespace NodeJS {
  interface ProcessEnv {
    /** 当前编译平台 */
    TARO_ENV: 'weapp' | 'swan' | 'alipay' | 'h5' | 'tt' | 'qq' | 'jd' | 'rn'
    /** 后端传输方式：http（直连）/ cloud（微信云托管） */
    TARO_APP_TRANSPORT?: 'http' | 'cloud'
    /** 后端 API 根地址，如 http://127.0.0.1:8000 */
    TARO_APP_API_BASE?: string
    /** 微信云托管环境 ID */
    TARO_APP_CLOUD_ENV?: string
    /** 微信云托管服务名 */
    TARO_APP_CLOUD_SERVICE?: string
  }
}
