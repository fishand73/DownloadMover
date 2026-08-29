# 迅雷下载搬运器

一个零第三方运行时依赖的轻量服务：持续监控迅雷下载目录，确认普通文件在指定时间内大小和修改时间均不再变化后，将其移动到目标目录，并通过网页实时展示当前任务与历史统计。

## 功能

- 实时显示正在下载/等待稳定的文件数，以及累计已移动文件数和大小
- 网页修改监控目录、目标目录、扫描间隔、稳定等待时间和临时扩展名
- 识别 `.xltd`、`.td`、`.part`、`.tmp`、`.download` 等临时文件，临时文件不会被移动
- 递归监控并保留相对子目录结构
- 目标文件重名时自动生成 `文件名 (1).ext`，不会覆盖已有文件
- 设置与移动历史持久化到 `/data`
- SSE 实时推送、健康检查、Docker Compose 一键运行

## 本地直接运行

需要 Python 3.11 或更高版本，不需要安装任何依赖。Windows PowerShell：

```powershell
New-Item -ItemType Directory -Force data, downloads, completed | Out-Null
$env:APP_DATA_DIR = "$PWD/data"
$env:MONITOR_DIR = "$PWD/downloads"
$env:DESTINATION_DIR = "$PWD/completed"
python -m app.main
```

打开 <http://localhost:8080>。首次运行会在 `data` 目录保存设置和移动历史；之后也可以直接在网页中修改监控路径。按 `Ctrl+C` 停止。

## Docker Compose 运行

先创建 `.env`，把宿主机目录映射到容器固定路径：

```dotenv
# Windows 推荐使用正斜杠
THUNDER_DOWNLOAD_DIR=D:/Downloads/Thunder
COMPLETED_DIR=D:/Media/Completed
WEB_PORT=8080
```

然后运行：

```bash
docker compose up -d --build
```

打开 <http://localhost:8080>。网页设置中的目录填写的是**容器内路径**，使用上面的 Compose 时应保持为 `/downloads` 和 `/completed`；宿主机的真实路径由 `.env` 中的挂载配置决定。

查看运行日志：

```bash
docker compose logs -f thunder-mover
```

停止服务：

```bash
docker compose down
```

## 直接构建镜像

```bash
docker build -t thunder-download-mover:latest .
docker run -d --name thunder-download-mover \
  -p 8080:8080 \
  -v /path/to/thunder:/downloads \
  -v /path/to/completed:/completed \
  -v thunder-mover-data:/data \
  --restart unless-stopped \
  thunder-download-mover:latest
```

## 完成判定

服务按文件计数和移动。满足下面所有条件时认为一个文件已完成：

1. 文件名不以配置中的临时扩展名结尾；
2. 文件大小和修改时间持续 `稳定等待` 秒没有变化；
3. 移动操作成功。

默认稳定等待为 10 秒。下载大文件、网络盘或迅雷写盘存在较长暂停时，建议在网页中改为 30–60 秒。若文件仍被程序独占，移动会失败并在下一次扫描时自动重试。

> 请不要把目标目录放进监控目录中，也不要反向嵌套；设置接口会拒绝这类配置。应用没有登录功能，不建议将 Web 端口直接暴露到公网。

## 本地测试

需要 Python 3.11 或更高版本：

```bash
python -m unittest discover -s tests -v
```
