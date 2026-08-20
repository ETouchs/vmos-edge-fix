/**
 * fix 版本主进程启动入口
 * 必须在业务模块加载前完成应用身份和数据目录隔离。
 */
import { app } from 'electron'
import path from 'path'

app.setName('VMOS Edge Fix')
app.setPath('userData', path.join(app.getPath('appData'), 'VMOS Edge Fix'))
