# CloudHub

## 毕设题目
**基于云电脑服务的集成式业务平台设计与实现**

## 项目定位
CloudHub 是一个 B/S 架构的云电脑业务平台。用户通过浏览器创建、启动、停止和重启云桌面实例（容器化桌面），并通过 NoVNC 访问远程桌面。

## 已实现功能（当前版本）
- 用户注册与登录（JWT 认证）
- 基于角色的权限控制（`admin` / `user`）
- 系统镜像管理（管理员创建，用户查询）
- 云实例管理（创建/查询/启动/停止/重启/删除/远程连接）
- 实例运行态监控（CPU、内存、网络、磁盘 I/O）
- 资源调度与准入控制（Best-Fit + 优先级队列）
- 审计日志记录（关键动作自动落库）
- 前端控制台（注册、登录、实例操作）
- 智能推荐与风险洞察（TOPSIS 推荐 + 审计异常评分）

## 技术栈
- 后端: FastAPI, SQLAlchemy, MySQL, Alembic
- 认证: python-jose (JWT), passlib[bcrypt]
- 配置: python-dotenv
- 前端: React + Vite
- 容器运行: Docker SDK for Python + Docker Engine
- 基础设施（开发环境）: Docker Compose (MySQL)

## 后端架构
- `backend/app/main.py`: API 入口，认证与业务接口
- `backend/app/models.py`: 数据模型（User/SystemImage/CloudInstance/AuditLog）
- `backend/app/schemas.py`: 请求/响应模型
- `backend/app/database.py`: 引擎、会话、依赖注入
- `backend/app/core/security.py`: 密码哈希与 JWT 工具
- `backend/app/services/runtime.py`: 云实例运行时服务层（Docker 容器编排）
- `backend/app/init_db.py`: 初始化建表

## 数据库设计
- `users`: 用户信息、角色、密码哈希
- `system_images`: 云桌面镜像模板
- `cloud_instances`: 用户实例、状态、资源限制、VNC 信息
- `audit_logs`: 审计追踪记录

## 快速运行
### 1. 启动 MySQL
项目根目录执行:
```bash
docker compose up -d mysql
```

### 2. 启动后端（需要 Docker Desktop 正常运行）
```bash
cd backend
python -m venv venv
# PowerShell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.init_db
uvicorn app.main:app --reload
```

后端文档地址:
- Swagger UI: `http://127.0.0.1:8000/docs`

### 3. 初始化管理员与镜像（建议）
1. 先通过 `POST /auth/register` 注册管理员账号（默认是 `user`）。
2. 直接在数据库把该用户 `role` 改为 `admin`。
3. 使用管理员登录后，通过 `POST /system-images` 创建至少一个镜像模板。

示例镜像创建请求:
```json
{
  "name": "Dev Environment",
  "docker_image_tag": "ubuntu-desktop:latest",
  "description": "Ubuntu cloud desktop",
  "default_cpu": 2,
  "default_ram": 4096
}
```

### 4. 启动前端
```bash
cd frontend
npm install
npm run dev
```

访问: `http://127.0.0.1:5173`

### 5. 云服务器创建实例（完整示例）
下面示例默认后端地址为 `http://127.0.0.1:8000`。

1. 注册普通用户：
```bash
curl -X POST "http://127.0.0.1:8000/auth/register" ^
  -H "Content-Type: application/json" ^
  -d "{\"username\":\"testuser\",\"email\":\"testuser@example.com\",\"password\":\"testpass123\",\"role\":\"user\"}"
```

2. 登录获取 Token：
```bash
curl -X POST "http://127.0.0.1:8000/auth/login" ^
  -H "Content-Type: application/x-www-form-urlencoded" ^
  -d "username=testuser&password=testpass123"
```
返回中会有 `access_token`，后续接口都要带：
`Authorization: Bearer <access_token>`

3. 管理员创建镜像模板（必须先有镜像才能创建实例）：
```bash
curl -X POST "http://127.0.0.1:8000/system-images" ^
  -H "Content-Type: application/json" ^
  -H "Authorization: Bearer <admin_token>" ^
  -d "{\"name\":\"Dev Environment\",\"docker_image_tag\":\"ubuntu-desktop:latest\",\"description\":\"Ubuntu cloud desktop\",\"default_cpu\":2,\"default_ram\":4096}"
```

4. 普通用户创建云服务器实例：
```bash
curl -X POST "http://127.0.0.1:8000/instances" ^
  -H "Content-Type: application/json" ^
  -H "Authorization: Bearer <access_token>" ^
  -d "{\"image_id\":1,\"name\":\"workspace-01\",\"cpu_limit\":2,\"ram_limit\":4096}"
```

5. 启动 / 停止 / 重启实例：
```bash
curl -X POST "http://127.0.0.1:8000/instances/1/start"  -H "Authorization: Bearer <access_token>"
curl -X POST "http://127.0.0.1:8000/instances/1/stop"   -H "Authorization: Bearer <access_token>"
curl -X POST "http://127.0.0.1:8000/instances/1/reboot" -H "Authorization: Bearer <access_token>"
```

6. 查看实例与审计日志：
```bash
curl "http://127.0.0.1:8000/instances"  -H "Authorization: Bearer <access_token>"
curl "http://127.0.0.1:8000/audit-logs" -H "Authorization: Bearer <access_token>"
```

说明：
- 创建实例时，后端会尝试创建对应 Docker 容器，并回写 `internal_ip` 与 `vnc_port`。
- 若返回 `502`，通常是 Docker 未启动或 `docker_image_tag` 对应镜像不存在。
- 若本机暂时不具备 Docker 环境，可将 `backend/.env` 设为 `RUNTIME_PROVIDER=mock` 再测试接口流程。

## 算法亮点（答辩可重点展示）
### 1) 云实例规格智能推荐（TOPSIS）
- 接口: `GET /analytics/recommendations?top_k=3`
- 目标: 在多指标权衡下给出更优镜像与推荐资源配置。
- 评价指标:
1. 性能（`default_cpu * default_ram`，效益型）
2. 成本（`cpu * ram`，成本型）
3. 熟悉度（用户历史使用频次，效益型）
4. 稳定性（按镜像族经验分级，效益型）
- 方法: 向量归一化 + 加权 + 理想最优/最劣解距离 + 贴近度排序。
- 权重（当前实现）: `performance 0.38 / cost 0.24 / familiarity 0.20 / stability 0.18`
- 前端展示: 仪表盘“智能建议与风险洞察”区域，支持“一键应用并去创建”。

### 1.1) 学术增强版推荐（EWM-TOPSIS）
- 接口: `GET /analytics/recommendations/academic?top_k=3`
- 方法: 先使用熵权法（Entropy Weight Method）根据样本离散度自动计算各指标客观权重，再使用 TOPSIS 排序。
- 学术价值: 避免纯人工赋权，权重可解释、可复现实验，适合论文中的对比实验（固定权重 TOPSIS vs EWM-TOPSIS）。

### 2) 审计日志异常检测（统计评分）
- 接口: `GET /analytics/anomalies?window_hours=24`
- 目标: 对用户行为做轻量风控，发现异常高频/敏感操作。
- 思路:
1. 按小时聚合行为数（敏感操作加权）
2. 计算基线均值、标准差、最新小时行为值
3. 计算 `z-score` 与突发比 `burst`
4. 输出 `risk_score (0-100)` 与原因标签
- 效果: 可在答辩中说明“平台不只是CRUD，还具备智能调度建议和安全洞察能力”。

## 核心接口
### 认证
- `POST /auth/register`
- `POST /auth/login`
- `GET /auth/me`

### 镜像
- `POST /system-images` (admin)
- `POST /system-images/bootstrap` (admin, 一键导入毕设预置镜像模板)
- `GET /system-images` (login required)

### 实例
- `POST /instances`
- `GET /instances`
- `GET /instances/metrics/running` (查看运行中实例资源使用情况)
- `DELETE /instances/{id}` (删除实例并清理容器)
- `GET /instances/{id}/connect` (自动启动实例并返回远程桌面访问地址)
- `POST /instances/{id}/start`
- `POST /instances/{id}/stop`
- `POST /instances/{id}/reboot`

说明:
- 运行监控接口仅返回真实运行时数据，不提供 mock 指标；请确保实例处于 `running` 且 Docker Runtime 可用。

### 调度与准入
- `GET /scheduler/nodes` (查看节点容量与已用资源)
- `GET /scheduler/queue` (admin, 查看调度队列)
- `POST /scheduler/dispatch` (admin, 手动触发队列调度)
- 创建/启动实例已接入调度器：资源不足时自动排队，资源释放后可再次调度。
- 节点总 CPU/总内存默认自动读取 Docker Host 实际容量（`docker info`），运行实例监控读取 Docker 实时 stats。
- 后台自动调度线程默认每 5 秒执行一次队列派发。
- 队列支持重试退避、超时失效与死信（`dead_letter`）状态。

### 远程访问安全
- `GET /instances/{id}/connect` 返回一次性短时令牌地址，而非直接暴露宿主端口。
- `GET /remote/access/{token}` 校验令牌后进入 CloudHub 网关路径（`/remote/gateway/{session}`），由后端反向代理远程桌面 HTTP/WS。
- `GET /instances/{id}/connect` 在发放访问令牌前执行应用层就绪检查（HTTP 页面 + noVNC WebSocket 探测），避免“端口已开但桌面未就绪”的假成功。

### 实验对比接口
- `GET /analytics/experiment/summary`：输出调度成功率、平均排队时长、死信数量、集群利用率与 EWM 权重，用于论文对比实验展示。

### 审计
- `GET /audit-logs`

### 分析与算法
- `GET /analytics/recommendations` (TOPSIS 推荐)
- `GET /analytics/recommendations/academic` (EWM-TOPSIS 学术增强版推荐)
- `GET /analytics/anomalies` (审计异常评分)

## 当前实现边界（用于论文说明）
- 当前已接入 Docker SDK，实例创建会实际创建容器并分配端口，启动/停止/重启会操作真实容器。
- 容器当前按最小可运行方式编排（默认映射容器 `5900/tcp`/`6901`/`3000` 到宿主随机端口），已接入 CloudHub 远程桌面网关代理（HTTP + WebSocket）。
- 如果开发机暂时没有 Docker 环境，可在 `.env` 设置 `RUNTIME_PROVIDER=mock` 使用模拟运行时。
- 若本地缺少目标镜像，后端会在创建实例时自动尝试 `docker pull` 对应 `docker_image_tag`。

## 快速模板（毕设专用）
- 前端“镜像管理”页面（管理员）可点击“导入预置模板”批量写入以下镜像：
1. `accetto/ubuntu-vnc-xfce-g3`
2. `accetto/fedora-vnc-xfce-g3`
3. `accetto/debian-vnc-xfce-g3`
4. `lscr.io/linuxserver/webtop:ubuntu-xfce`
5. `lscr.io/linuxserver/webtop:debian-xfce`
6. `lscr.io/linuxserver/webtop:fedora-xfce`
- 前端“创建新实例”卡片支持一键套用快速模板（自动填充实例名/CPU/RAM，并自动匹配镜像）。
- 仪表盘实例卡支持“进入桌面”按钮，会调用 `GET /instances/{id}/connect` 并打开远程桌面地址。

## 镜像差异说明（重要）
- 不同实例“看起来像同一个系统”通常是正常现象：很多模板使用了同一类桌面基镜像（如 XFCE + NoVNC），入口页面和主题风格接近。
- CloudHub 当前的镜像差异主要体现在：
1. 基础发行版（Ubuntu / Debian / Fedora）
2. 预装软件与依赖（开发工具、浏览器、语言运行时）
3. 资源默认值（CPU / RAM）
- 结论：如果未做镜像级个性化（壁纸、主题、预装应用），仅凭视觉会“很像”。

### 建议的可演示镜像策略
- 优先使用已验证可运行的桌面镜像做答辩演示，避免“能创建但进不去桌面”的情况。
- 建议在镜像模板中标记“推荐/实验”两类：
1. 推荐：默认展示，保证可创建、可启动、可进入桌面
2. 实验：仅测试用途，不作为现场演示主流程
- 建议在模板描述中写清楚：发行版、桌面环境、预装软件、适用场景（开发/办公/轻量测试）。

### 建议的模板字段规范
创建 `system_images` 时建议统一描述格式（便于前端展示差异）：
- `name`: 如 `Ubuntu 22.04 Dev Desktop`
- `docker_image_tag`: 精确到可复现标签，避免 `latest` 漂移
- `description`: 包含发行版 + 桌面环境 + 预装软件
- `default_cpu/default_ram`: 按场景给默认规格

## .env 示例
`backend/.env`
```env
DATABASE_URL=mysql+pymysql://root:password@localhost:3306/cloudhub_db
SECRET_KEY=replace_with_a_strong_secret_key
ACCESS_TOKEN_EXPIRE_MINUTES=120
RUNTIME_PROVIDER=docker
HOST_TOTAL_CPU=16
HOST_TOTAL_RAM=32768
HOST_NODE_NAME=node-local-1
QUEUE_MAX_RETRIES=3
QUEUE_TIMEOUT_SEC=900
QUEUE_RETRY_BASE_SEC=10
REMOTE_GATEWAY_SESSION_TTL_SEC=300
REMOTE_PROXY_TIMEOUT_SEC=75
```

## 答辩演示建议（3 分钟版本）
1. 先展示“创建实例”与“远程连接”完成核心业务闭环。
2. 回到仪表盘展示“TOPSIS 推荐列表”，点击“一键应用并去创建”，说明多指标决策逻辑。
3. 切到“审计日志”，执行几次实例操作后回仪表盘查看风险分数变化，说明风控思路。
4. 强调可扩展方向：后续可替换为 AHP/机器学习模型、接入 Prometheus 指标做在线学习调参。

## 本轮升级（2026-02）

### 审计防篡改链
- `audit_logs` 新增字段：`prev_hash`、`event_hash`、`ip_address`、`user_agent`。
- 审计写入时自动计算链式哈希（前序哈希 + 当前事件），用于检测日志是否被篡改。
- 新增接口：`GET /audit-logs/integrity?sample_limit=1000`（管理员）。

### 登录异常检测
- 新增表：`login_events`，记录登录成功/失败、来源IP、UA、失败原因。
- 登录接口 `/auth/login` 已接入登录行为记录与审计。
- 新增接口：`GET /security/login-anomalies?window_minutes=60`，输出异常账号风险评分。

### 审计模块可用性升级
- `GET /audit-logs` 升级为服务端分页筛选：
  - `page`, `page_size`, `keyword`, `category`, `severity`, `sort`, `start_time`, `end_time`
- 返回字段新增：`username`, `user_role`, `category`, `severity`, `chain_valid`
- 新增汇总接口：`GET /audit-logs/summary`
- 前端审计页新增：
  - 风险等级筛选、时间窗筛选、服务端分页、CSV导出
  - 登录异常账号面板
  - 审计链完整性状态面板（管理员）



## ��ȫ��ǿ��2026-03��
- Զ�̷��� Token��һ���ԡ���ʱ��Ч��`REMOTE_ACCESS_TOKEN_TTL_SEC`����Ĭ�ϰ� IP �󶨣�`REMOTE_ACCESS_BIND_IP=true`����
- Token ��ά�ȣ�`user_id + instance_id (+ IP����ѡ)`����ʹ�û���� Token �ᱻ�ܾ���
- ����Զ�̻Ự����ֶΣ�`source_ip`��`login_source`��`duration_seconds`��`disconnect_reason`��`abnormal_terminated`��
- �����ӿڣ�`GET /audit-logs/remote-sessions`��֧�ַ�ҳ���ؼ��֡����쳣ɸѡ����

### ������������
```env
REMOTE_ACCESS_TOKEN_TTL_SEC=120
REMOTE_ACCESS_BIND_IP=true
REMOTE_GATEWAY_SESSION_TTL_SEC=300
REMOTE_PROXY_TIMEOUT_SEC=75
```

## ����ֲ㣨Base + Profile��
- Base��`system_images` �е� Docker �����������Ubuntu/Fedora/Debian/Webtop����
- Profile��ʵ������ʱѡ���������ã������ƻ�������ʵ�֡�ͬһ Base �ೡ������

### �����ӿ�
- `GET /system-images/profiles`����ȡ��ѡ Profile �б�������˵�����Ƽ���Դ����

### ����ʵ������
- `profile_key`����ѡ��Ĭ�� `desktop_standard`��
- ��ǰ���ã�`desktop_standard`��`dev_python`��`dev_web`��`data_science`��`ops_toolkit`��
