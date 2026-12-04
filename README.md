# 非遗文化传承保护平台

非遗传承人、保护单位和专家协作管理非遗项目申报、传承人认定、技艺记录、文化活动组织和濒危等级评估，确保每项非遗技艺得到系统性记录与活态传承。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 非遗项目 | `heritage_item` | 项目档案 | 项目名称、所属类别、申报地区 |
| 传承人名录 | `inheritor` | 传承人 | 姓名、代表技艺、传承谱系 |
| 技艺实录 | `skill_record` | 记录影像 | 关联项目、记录日期、记录形式 |
| 传习所 | `workshop` | 传习场所 | 场所名称、依托单位、学员容量 |
| 授徒记录 | `training` | 授徒台账 | 师傅姓名、徒弟姓名、传授技艺 |
| 展演活动 | `exhibition` | 活动方案 | 活动名称、展演形式、举办时间 |
| 田野调查 | `survey` | 调查报告 | 调查地点、调查对象、发现内容 |
| 濒危评估 | `endangerment` | 评估档案 | 评估项目、濒危等级、评估依据 |
| 专项经费 | `funding` | 经费拨付 | 拨款项目、拨付金额、用途说明 |
| 专家评审 | `audit` | 评审意见 | 评审项目、评审专家、评审结论 |
| 文献档案 | `documentation` | 文献条目 | 文献标题、文献类型、索引编号 |
| 修复保护 | `restoration` | 修复记录 | 修复对象、病害描述、修复方案 |
| 文创开发 | `product_dev` | 产品档案 | 产品名称、融入技艺、设计稿号 |
| 民俗节庆 | `festival` | 节庆安排 | 节庆名称、举办地点、时间安排 |
| 数字档案 | `digital_archive` | 数字化 | 源文件、格式转换、分辨率 |
| 合作交流 | `cooperation` | 合作协议 | 合作方、合作内容、签署日期 |
| 知识产权 | `rights` | 产权登记 | 权利类型、登记号、权利人 |
| 年度报告 | `annual_report` | 年报档案 | 报告年度、完成事项、资金使用 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 合作交割清单（合作到期逐件交割）

合作协议逐份签订；到期时法务通过「合作交割清单」一次提交，把同一份协议下的成果逐件核验、逐条处置。
前端入口为左侧导航「合作交割清单」（路由 `/delivery`，视图 `frontend/src/views/DeliveryView.vue`），
领域逻辑在 `backend/app/services/delivery.py`，接口在 `backend/app/routers/delivery.py`
（主路径 `/api/delivery-lists`，并兼容 `/api/delivery/*`、`/api/handover-lists`、
`/api/cooperation/delivery-lists` 与通用资源键 `/api/delivery_list`）。

核心规则（均有 `backend/tests/test_delivery.py` 覆盖）：

- 清单分件按范围归一为 `样品归还 / 成果交割 / 照片展示 / 实物商品使用`；
  处置结论包括 `已交割`、`照片展示保留`、`保护期延期`、`争议待处理`、
  `未归还不予交割`、`不在协议范围`。延期与争议分件逐条给出原因并保留原协议引用。
- 只有**协议已签订且覆盖该范围、分件确已归还**才签发释放凭据
  （凭据号形如 `JG<日期>-L<清单id>-<分件序号>`）；凭据与 `(协议, 件号, 范围)` 一一绑定，
  重复提交同一清单（按清单编号或内容指纹幂等）不重复释放，跨清单重复范围沿用原凭据，
  已释放凭据不得换给别件或别范围。
- 提交前做整单核验：结构/引用类硬失败时整批不落库（多模块事务回滚，从原清单状态恢复）；
  争议、保护期、未归还、不覆盖属于逐条登记的非释放结论，不影响清单受理。
- 件乙的**照片展示**只保留原协议已批准的展示期（原合作方合法保留的下一场照片展出期限），
  不发凭据、不办理实物许可，不得扩展成两份独占实物许可；件乙的**实物商品使用**凭
  下一期权利人的独立许可完成交割并签发凭据。两条线在清单、台账和 `/api/delivery-lists/{id}/trace`
  中分别回查（`photo_retention` 与 `product_reregistration`）。
- 实物商品使用可 `mode=issue` 立即向下一期权利人办理发放，或 `mode=review` 先留待分项复核；
  登记 `/api/delivery-lists/{id}/exhibition-end`（原项目展示结束）后才能 `展后发放`。
- 知识产权登记（`POST /api/rights` 的 `values` 中带 `交割凭据`/`release_no` 与 `消费范围`，
  或对已建登记调用 `POST /api/rights/{id}/consume-delivery`）在同一事务内消费清单**实际释放**的
  凭据范围：范围/权利人不一致、凭据已消费、凭据不存在（照片/争议/保护期范围）一律拒绝，
  未释放范围不能重发。
