# 默认外壳胶片（可选，不入库）

本目录**不附带任何视频文件**：版权视频不应随仓库或发布包分发。

如果你希望打开页面时自动放入一段默认外壳视频：

1. 准备一段你**拥有使用权/分发权**的普通视频（MP4 / MOV / M4V / MKV / WebM）；
2. 把它命名为 `default_shell.mp4` 放进本目录；
3. 源码运行（`启动影匣.bat`）会直接读取 `CineVault\assets\default_shell.mp4`；
4. 若要打进 Rust 单文件版：`powershell -ExecutionPolicy Bypass -File .\build.ps1 -IncludeDefaultShell`。

`default_shell.mp4` 已被 `.gitignore` 忽略，不会被提交；请勿把无分发权的视频提交到仓库或 Release。

也可以完全不用默认胶片：打开页面后直接拖入 / 选择你这一次想用的外壳视频即可。
