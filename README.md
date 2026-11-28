<div align="center">

# 抬棺双人游戏 · Taiguan

**黑白维多利亚风双人抬棺协作游戏 —— 服务器权威运算，手机只发按键**

[![Language](https://img.shields.io/badge/language-HTML-e34f26?logo=html5&logoColor=white)](#)
[![Python](https://img.shields.io/badge/python-3-3776ab?logo=python&logoColor=white)](#)
[![Platform](https://img.shields.io/badge/platform-web%20%2F%20mobile-4b5563)](#)
[![No Build](https://img.shields.io/badge/build-none-brightgreen)](#)

</div>

## 简介

抬棺双人游戏是一款黑白维多利亚风格的双人协作网页小游戏：两名抬棺人一前一后扛起棺材，棺材上还躺着一位。步调一致才能平稳前行——走岔了棺材就会倾斜，上面那位会往低处滑；滑落、翻棺或有人掉进坑里，都算送葬失败。协力走完石板路，把棺材送进墓园拱门即为通关。

项目由**单文件网页客户端**（`index.html`）与**Python 权威服务器**（`server.py`）组成：在线联机时，两部手机是瘦客户端，只负责发送按键、渲染画面，全部物理运算都在服务器上运行。

> 在线试玩（作者部署）：<http://8.138.204.11/taiguan/>

## ✨ 功能特性

- **本地双人**：同一台设备同屏协作，左 `A / D` + `W`，右 `← / →` + `↑`；移动端左右各一套虚拟摇杆 + 跳跃按钮。
- **单人练习**：只控制后位抬棺人，前位由电脑自动配合。
- **在线联机**：一人创建房间获得 5 位房间码，另一人输码加入，各控制一名抬棺人；仅房主可发起开始。
- **服务器权威运算**：联机时物理 60Hz 演算、30Hz 状态下发，两端画面严格一致，客户端无法作弊改状态。
- **失误判定**：棺材倾斜超限、尸体滑落或抬棺人掉坑均判定失败，并在 HUD 中实时显示倾斜度与进度。
- **隐藏彩蛋**：空中随机漂浮金色「雅」字，吃到后两名抬棺人获得 2 秒无敌快速飞行（不掉坑、不翻棺、1.8 倍速）。

## 🧱 技术栈 / 架构

| 层 | 技术 |
| --- | --- |
| 客户端 | 单文件 HTML5 + Canvas + 原生 JavaScript（`requestAnimationFrame`），无构建步骤 |
| 服务器 | Python 3 + `websockets` + `asyncio`，固定步长 `dt=1/60` |
| 传输 | WebSocket（JSON 文本帧：输入 `{l,r,j}`、房间控制、状态快照） |
| 部署 | nginx 反向代理 + systemd 服务 |

联机链路：

```
手机 --WebSocket--> nginx :80 /taiguan/ws/ --> server.py 127.0.0.1:8765
```

- `server.py`：权威游戏服务器，60Hz 运算、30Hz 广播；房主才能开始，客人点开始会被拒绝。
- `index.html`：游戏客户端；本地双人 / 单人模式的物理仍在浏览器内本地运行。

## 🚀 快速开始 / 构建

无需构建。客户端是纯静态文件，服务器只需 Python 3 与 `websockets`。

**本地运行（单机 / 局域网）**

```bash
# 1. 安装服务器依赖
pip install websockets
# 或 Debian/Ubuntu：apt-get install -y python3-websockets

# 2. 启动权威服务器（监听 127.0.0.1:8765）
python3 server.py

# 3. 用任意静态服务器托管客户端，浏览器打开 index.html
python3 -m http.server 8000
# 访问 http://localhost:8000/index.html
```

> 仅玩「本地双人 / 单人练习」时物理在浏览器内运行，直接打开 `index.html` 即可；「在线联机」需要 `server.py` 在运行，并由前端配置的地址通过 WebSocket 连接。

**服务器部署（nginx + systemd）**

```bash
# 放置文件
mkdir -p /opt/taiguan /var/www/taiguan
cp server.py /opt/taiguan/server.py
cp index.html /var/www/taiguan/index.html

# 在 nginx 80 端口 server 块中加入 WebSocket 反向代理
# deploy/fix-nginx.py 可辅助写入以下配置：
#   location /taiguan/ws/ {
#       proxy_pass http://127.0.0.1:8765;
#       proxy_http_version 1.1;
#       proxy_set_header Upgrade $http_upgrade;
#       proxy_set_header Connection "upgrade";
#       proxy_set_header Host $host;
#       proxy_read_timeout 3600s;
#       proxy_send_timeout 3600s;
#   }

# systemd 服务
cp taiguan.service /etc/systemd/system/taiguan.service
systemctl daemon-reload
systemctl enable --now taiguan
systemctl reload nginx
```

## 📂 目录结构

```
.
├── index.html            # 单文件游戏客户端（Canvas + 原生 JS）
├── server.py             # 服务器权威游戏服务器（Python + websockets）
├── taiguan.service       # systemd 服务单元
├── deploy/
│   └── fix-nginx.py      # 幂等写入 /taiguan/ws/ 反代配置的部署脚本
├── test_two_clients.py   # 端到端联机测试（建房/加入/开始/通关/30Hz）
└── README.md
```

## 🧪 测试

在能访问服务器的机器上运行端到端测试，覆盖建房 / 加入 / 开始、走到墓园通关、约 30Hz 下发、雅字出现等：

```bash
python3 test_two_clients.py
```

## 📄 许可 / 致谢

本仓库当前**未附带 LICENSE 文件**，也未在 README 中作版权或免责声明。如需商用或再分发，请与作者联系确认授权。游戏中「雅」字彩蛋为作者埋设的隐藏内容，仅作娱乐。
