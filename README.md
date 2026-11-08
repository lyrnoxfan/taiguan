# 抬棺双人游戏

黑白维多利亚风双人抬棺协作游戏：两名抬棺人一前一后扛起棺材，棺材上还躺着一位。
步调不一致，棺材就会倾斜，上面那位会往低处滑；滑下去、翻了棺、或谁掉进坑里，
都算送葬失败。协力走完石板路，把棺材送进墓园拱门。

在线地址（ali-gz）：http://8.138.204.11/taiguan/

## 玩法

- **本地双人**：同一台设备，左 A / D + W，右 ← / → + ↑；手机上左右各一套虚拟摇杆 + 跳按钮
- **单人练习**：控制后位，前位由电脑配合
- **在线联机**：一人创建房间拿 5 位房间码，另一人输码加入，各控一个抬棺人

要点：上台阶、过断口要**各人在自己到边的时候跳**，不要两个人同时跳——
两人相距 195px，一起跳会让后面那位落在坑里。

## 架构：服务器权威运算

两个手机是瘦客户端，只发按键、只管渲染，**物理全在服务器上跑**：

```
手机 --WebSocket--> nginx :80 /taiguan/ws/ --> server.py 127.0.0.1:8765
```

- `server.py`：Python + `websockets`，60Hz 运算、30Hz 下发状态，
  房主才能开始，客人点开始会被服务器拒绝
- `index.html`：游戏客户端（单文件，无构建步骤），本地双人/单人模式仍在浏览器本地跑物理
- 状态格式与失败判定见 `server.py` 顶部的注释

隐藏功能：空中会随机出现一个金色**雅**字，吃到后两人获得 2 秒无敌快速飞行
（不掉坑、不翻棺、1.8 倍速），游戏里不作任何说明。

## 部署（ali-gz，Debian 12）

```bash
# 1. 装依赖、放文件
apt-get install -y python3-websockets
mkdir -p /opt/taiguan /var/www/fanzha/taiguan
cp server.py /opt/taiguan/server.py
cp index.html /var/www/fanzha/taiguan/index.html
chmod 644 /var/www/fanzha/taiguan/index.html

# 2. nginx：在 80 端口 server 块里加反代（deploy/fix-nginx.py 会自动加）
#    location /taiguan/ws/ {
#        proxy_pass http://127.0.0.1:8765;
#        proxy_http_version 1.1;
#        proxy_set_header Upgrade $http_upgrade;
#        proxy_set_header Connection "upgrade";
#        proxy_set_header Host $host;
#        proxy_read_timeout 3600s;
#        proxy_send_timeout 3600s;
#    }

# 3. systemd 服务
cp taiguan.service /etc/systemd/system/taiguan.service
systemctl daemon-reload
systemctl enable --now taiguan
systemctl reload nginx
```

注意：443 被 sing-box 占着、3899 被 ncmm 占着，只能走 80 端口 nginx 反代；
不要用没加引号的 heredoc 写 nginx 配置，`$http_upgrade` 会被 shell 吃掉。

## 测试

```bash
python3 test_two_clients.py   # 在服务器上跑：建房/加入/开始、走到墓园通关、30Hz、雅字出现
```

机器人通关实测：13 秒左右走到墓园，两个客户端看到的状态完全一致。
