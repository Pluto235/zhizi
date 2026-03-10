# Sophon Proton

Sophon Proton 是一个轻量级的实验室共享 GPU 服务器看板，面向局域网内的多人共享服务器场景。

产品英文名统一为 `Sophon Proton`。中文说明中可提及其灵感来源于《三体》中的“智子”，但仓库目录仍保持当前路径 `/home/server/zhizi` 不变。

## 项目目标

Sophon Proton 用于回答几类最核心的问题：

- 服务器现在是否繁忙
- 谁在线
- 谁在占用 CPU / 内存 / GPU
- 4 张 GPU 分别被谁占用
- 当前任务更像是 `slurm`、`notebook` 还是 `interactive`
- 最近谁登录过这台机器

## 当前实现

- Flask 轻量服务
- PAM 登录，直接复用 Ubuntu 现有账号密码
- 登录后访问全局共享看板
- 3 秒自动刷新
- 总览区、CPU 区、GPU 区、内存区、磁盘区
- 当前在线用户
- 当前有资源占用的用户
- 活跃进程列表
- 最近登录记录
- `/healthz` 健康检查接口
- GPU / Slurm 命令失败时页面可降级
- 快照缓存与陈旧缓存回退
- GPU 区提供每张卡的状态分类：
  - `Idle`
  - `Active`
  - `Compute`
  - `Memory Hold`
- CPU 区支持基于 `lscpu` 的 socket 分组展示，避免双路机器被误读成单路平铺

## 项目路径

所有代码均在：

```text
/home/server/zhizi
```

目录结构：

```text
/home/server/zhizi
├── backend
├── frontend
├── deploy
├── scripts
├── tests
├── requirements.txt
├── start_proton.py
└── README.md
```

## 运行环境

- Ubuntu 22.04
- 单机共享服务器
- 双路 CPU
- 4 x Tesla V100
- Slurm
- 用户通过 SSH 登录
- 局域网访问
- Conda 环境

推荐 Conda 环境路径：

```bash
/home/server/anaconda3/envs/proton_env
```

激活方式：

```bash
conda activate proton_env
```

或：

```bash
conda activate /home/server/anaconda3/envs/proton_env
```

## 依赖

依赖声明见：

[`requirements.txt`](/home/server/zhizi/requirements.txt)

当前项目依赖包括：

- `Flask`
- `Flask-Login`
- `psutil`
- `python-pam`
- `waitress`

如需安装：

```bash
cd /home/server/zhizi
conda activate /home/server/anaconda3/envs/proton_env
pip install -r requirements.txt
```

启动脚本会先检查以下 Python 模块是否存在，缺失时直接报错退出：

- `flask`
- `flask_login`
- `psutil`
- `pam`
- `waitress`

## 启动

### 方式 1：直接启动

```bash
cd /home/server/zhizi
conda activate /home/server/anaconda3/envs/proton_env
python start_proton.py
```

### 方式 2：脚本启动

```bash
cd /home/server/zhizi
./scripts/start_proton.sh
```

### 方式 3：tmux 调试启动

```bash
cd /home/server/zhizi
./scripts/tmux_start_proton.sh zhizi
```

## 当前访问地址

默认监听：

```text
0.0.0.0:8765
```

局域网内通常可通过下列形式访问：

```text
http://服务器IP:8765/login
```

例如当前机器实际使用过的地址：

```text
http://10.148.240.220:8765/login
```

## 登录方式

- 登录页只负责认证，不公开仪表盘内容
- 登录使用服务器现有 Ubuntu 账号密码
- 所有登录用户都可以查看全局共享状态

## 页面结构

当前页面至少保留：

- 总览区
- CPU 区
- GPU 区
- 内存区
- 磁盘区
- 当前在线用户
- 当前有资源占用的用户
- 最近登录记录

在线用户列表与资源占用用户列表是两个独立区块，不混用。

## GPU 看板说明

GPU 区是 Sophon Proton 的核心：

- 每张 GPU 独立显示为卡片
- 展示 GPU 编号、型号、利用率、显存、温度、功耗
- 显示当前占用用户
- 显示每个用户在该卡上的显存占用
- 显示用户对应的任务类型标签：
  - `slurm`
  - `notebook`
  - `interactive`
- 如可稳定获取，会显示相关 Slurm job id
- 明确标记空闲卡
- 对“显存高但利用率低”的情况显示 `Memory Hold`
- 对高利用率计算中的卡显示 `Compute`

## 资源统计口径

- 用户资源按 Linux 用户聚合
- CPU 为 Linux 风格聚合，允许超过 100%
- 内存按用户聚合，不做进程级内存明细
- Slurm 任务计入用户资源列表
- 用户资源列表中的 Slurm job id 最多显示 10 条
- 超过 10 条时显示前 10 条并标记还有更多
- 最近登录记录保留最近 20 条

## 数据来源

- CPU / 内存 / 磁盘：`psutil`
- CPU 拓扑：`lscpu`
- 在线用户：`who`
- 最近登录：`last`
- 进程：`ps`
- GPU：`nvidia-smi`
- Slurm：`squeue`

## 磁盘范围

只显示真正相关的本地存储：

- SSD
- 已挂载机械硬盘

忽略：

- `tmpfs`
- `loop`
- `overlay`
- Docker / 容器虚拟挂载
- 系统伪文件系统

## 安全与稳定性

当前版本已处理的关键点：

- 登录、登出表单增加 CSRF 防护
- 登录失败增加内存级节流，降低暴力尝试风险
- 显式设置 session cookie 安全项
- 未登录无法访问主页面和仪表盘 API
- 快照生成失败时自动回退到旧缓存
- GPU / Slurm 不可用时不会导致整页崩溃
- 日志同时写标准输出和滚动文件

当前 session 安全相关配置：

- `SESSION_COOKIE_HTTPONLY = True`
- `SESSION_COOKIE_SAMESITE = Lax`
- `SESSION_COOKIE_SECURE` 可配置
- `Flask-Login session_protection = strong`

## 配置项

可用环境变量：

- `PROTON_HOST`
  - 默认：`0.0.0.0`
  - 作用：监听地址
- `PROTON_PORT`
  - 默认：`8765`
  - 作用：监听端口
- `PROTON_SECRET_KEY`
  - 默认：未设置时启动时自动生成
  - 作用：Flask session 密钥
- `PROTON_REFRESH_SECONDS`
  - 默认：`3`
  - 作用：前端自动刷新周期
- `PROTON_SNAPSHOT_CACHE_SECONDS`
  - 默认：`2`
  - 作用：后端快照缓存 TTL
- `PROTON_LOG_DIR`
  - 默认：`/home/server/zhizi/logs`
  - 作用：日志目录
- `PROTON_LOG_LEVEL`
  - 默认：`INFO`
  - 作用：日志等级
- `PROTON_SESSION_COOKIE_SECURE`
  - 默认：`0`
  - 作用：是否强制仅 HTTPS 发送 session cookie
- `PROTON_SESSION_LIFETIME_MINUTES`
  - 默认：`720`
  - 作用：session 生命周期
- `PROTON_LOGIN_RATE_LIMIT_ATTEMPTS`
  - 默认：`8`
  - 作用：单个来源+用户名在窗口期内允许的失败次数
- `PROTON_LOGIN_RATE_LIMIT_WINDOW_SECONDS`
  - 默认：`300`
  - 作用：登录失败计数窗口期

示例：

```bash
PROTON_PORT=9000 PROTON_LOG_LEVEL=DEBUG python start_proton.py
```

## 日志

默认日志目录：

```text
/home/server/zhizi/logs
```

日志文件：

```text
/home/server/zhizi/logs/proton.log
```

查看方式：

```bash
tail -f /home/server/zhizi/logs/proton.log
```

## 健康检查

接口：

```text
GET /healthz
```

示例：

```bash
curl --noproxy '*' http://127.0.0.1:8765/healthz
```

返回示例：

```json
{
  "status": "ok",
  "service": "sophon-proton",
  "cache_available": false,
  "refresh_seconds": 3,
  "snapshot_cache_seconds": 2
}
```

## systemd

服务文件：

[`deploy/proton.service`](/home/server/zhizi/deploy/proton.service)

安装示例：

```bash
sudo cp /home/server/zhizi/deploy/proton.service /etc/systemd/system/proton.service
sudo systemctl daemon-reload
sudo systemctl enable --now proton
sudo systemctl status proton
```

查看服务日志：

```bash
journalctl -u proton -f
```

推荐常驻运行方式：

- `systemd` 负责拉起
- `waitress` 负责提供 WSGI 服务

## 测试

执行：

```bash
cd /home/server/zhizi
/home/server/anaconda3/envs/proton_env/bin/python -m unittest discover -s tests -v
```

## 当前限制

- 当前主要面向局域网使用
- 当前没有做公网暴露方案
- 登录速率限制为进程内存级，不是跨进程共享限流
- GPU 任务类型和 job 归属仍以轻量推断为主，不追求重型作业关联系统

## 开发原则

- 保持轻量 Flask 路线
- 不引入重型前端框架
- 优先稳定、可读、低维护成本
- GPU 看板优先级最高
- 页面风格保持克制、科研风、控制台感，而不是娱乐化 UI
