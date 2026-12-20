const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('fernlensNative', {
  openImageDialog: () => ipcRenderer.invoke('open-image-dialog'),
  openVideoDialog: () => ipcRenderer.invoke('open-video-dialog'),
  saveImageDialog: (defaultName) => ipcRenderer.invoke('save-image-dialog', { defaultName }),
  saveVideoDialog: (defaultName) => ipcRenderer.invoke('save-video-dialog', { defaultName }),
  writeFile: (filePath, bytes) => ipcRenderer.invoke('write-file', { filePath, bytes }),
  openExternal: (url) => ipcRenderer.invoke('open-external', url),
})
