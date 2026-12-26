# 发运单生成器（桌面版）

## 项目简介

发运单生成器是一款离线桌面应用，用于解决ERP系统中多级BOM数据的发运单生成问题。

### 核心功能

- **数据导入**：支持导入Excel/CSV格式的多级BOM数据
- **树结构显示**：将平面数据转换为可视化树结构
- **发运配置**：在树节点上配置发运主体、发运方式等信息
- **自动计算**：递归计算最终数量，三重聚合
- **数据导出**：导出格式化的Excel发运单

### 解决的问题

1. 同一物料号在不同发运方式下的数量拆分
2. 同一物料号在不同发运主体下的分开显示
3. 打捆件内部子件的边界处理
4. 递归计算所有物料的最终数量
5. 同一子物料在不同父物料下可有不同的发运配置

---

## 技术栈

| 技术 | 版本 | 用途 |
|------|------|------|
| Python | 3.9+ | 开发语言 |
| PyQt5 | 5.15+ | GUI框架 |
| Pandas | 1.3+ | 数据处理 |
| OpenPyXL | 3.0+ | Excel处理 |
| PyInstaller | 5.0+ | 打包工具 |

---

## 项目结构

```
发运单生成器/
├── main.py                    # 主程序入口
├── version.py                 # 版本唯一来源
├── requirements.txt           # 依赖包列表
├── LICENSE                    # MIT 开源协议
├── README.md                  # 项目说明
├── CHANGELOG.md               # 更新日志
│
├── ui/                        # 界面模块（Mixin 模式）
│   ├── __init__.py
│   ├── main_window.py         # 主窗口骨架（初始化、布局）
│   ├── tree_mixin.py          # 树结构操作
│   ├── config_mixin.py        # 节点配置操作
│   ├── batch_mixin.py         # 批量操作和物料管理
│   ├── undo_mixin.py          # 撤销/恢复
│   ├── progress_mixin.py      # 进度保存/加载
│   ├── preview_mixin.py       # 计算、预览、导出
│   ├── entity_mixin.py        # 发运主体定义 UI
│   └── config_dialog.py       # 配置对话框
│
├── core/                      # 核心逻辑模块
│   ├── __init__.py
│   ├── bom_parser.py          # BOM数据解析器
│   ├── tree_builder.py        # 树结构构建器
│   ├── calculator.py          # 计算引擎
│   ├── exporter.py            # 导出器
│   ├── shipping_sort.py       # 统一分组与排序规则
│   ├── shipping_validation.py # 统一发运配置校验
│   ├── entity_config.py       # 发运主体配置管理
│   └── progress_config.py     # 进度文件读写
│
├── models/                    # 数据模型模块
│   ├── __init__.py
│   └── bom_node.py            # BOM节点数据模型
│
├── utils/                     # 工具模块
│   ├── __init__.py
│   └── helpers.py             # 辅助函数
│
├── config/                    # 配置文件
│   ├── entity_definition.json # 发运主体定义
│   └── shipping_presets.json  # 发运预设配置
│
├── assets/                    # 资源文件
│   ├── app.ico                # 应用图标
│   └── app.png                # 图标源图
│
├── docs/                      # 文档
│   ├── 使用说明.md            # 使用说明
│   ├── 配置保存说明.md        # 配置文件位置与写入机制
│   ├── 打包发布说明.md        # 打包、安装包与升级迁移说明
│   └── 待办事项.md            # 待办与遗留记录
│
└── tests/                     # 自动化回归测试套件
```

---

## 快速开始

### 环境要求

- Python 3.9 或更高版本
- Windows 10/11 操作系统

### 安装依赖

```bash
# 克隆项目
git clone https://github.com/johnhowe197/fayundan-generator.git
cd fayundan-generator

# 安装依赖
pip install -r requirements.txt
```

### 运行程序

```bash
python main.py
```

### 打包成EXE

```bash
# 安装PyInstaller
pip install pyinstaller

# 推荐：onedir 打包（产物 dist/ShippingOrderGenerator2.8.2/，含 EXE 与 _internal/）
pyinstaller "_local/packaging/发运单生成器v2.8.2-onedir.spec"

# 便携备选：onefile 打包（保留的历史配置）
pyinstaller "_local/packaging/发运单生成器v2.6.0.spec"
```

安装包（需 Inno Setup 6.3+，先完成 onedir 打包）：

```powershell
iscc /DAppVersion=2.8.2 "_local\packaging\installer.iss"
```

产物为 `dist/installer/发运单生成器-2.8.2-setup.exe`。数据目录规则、升级与
卸载说明见 [docs/打包发布说明.md](docs/打包发布说明.md)。

---

## 使用说明

> 详细操作指南、快捷键速查与常见问题见 [docs/使用说明.md](docs/使用说明.md)。

### 1. 导入BOM数据

1. 点击工具栏的"导入BOM数据"按钮
2. 选择从ERP导出的Excel或CSV文件
3. 系统自动清洗和映射字段
4. 树结构自动显示

> **重要**：请保持 ERP 导出的原始行序，不要按物料号重新排序、筛选后粘贴或跨文件合并。父节点匹配依赖深度优先行序，重排后可能把子物料挂到同名父节点的另一个实例下。

### 2. 维护发运配置

1. 在树结构中双击节点
2. 在弹出的对话框中设置：
   - 是否展开
   - 发运主体
   - 发运方式
   - 备注
3. 点击"确定"保存配置

### 3. 计算发运单

1. 配置完成后，点击"计算"按钮
2. 系统自动计算最终数量和聚合
3. 右侧表格显示计算结果

### 4. 导出发运单

1. 点击"导出发运单"按钮
2. 选择保存位置和文件格式
3. 生成格式化的发运单文件

---

## 核心算法

### 最终数量计算

```
最终数量 = 该物料自身用量 × 所有上级用量的连乘

递归公式：
  顶级节点：最终数量 = 自身数量
  子节点：最终数量 = 自身数量 × 父节点最终数量
```

### 三重聚合

```
聚合维度：物料号 + 发运主体 + 发运方式 + 备注

总数量 = SUM(该维度组合下所有物料的最终数量)
总重 = 总数量 × 净重
```

### 分组排序

```
分组排序：
  - 01-89：1（物理分组）
  - 98：2（打捆发运）
  - 90-97：3（增供/液压等）
  - 99：4（整合装箱）
  - 00：5（特殊）
  - 其他未定义：6

组内排序：
  - B：1（打捆）
  - A：2（散装）
  - C：3（装箱）
  - D：4（特殊）
  - 同方式下有备注排在无备注前，再按物料号升序
```

---

## 常见问题

### Q1: 导入数据后树结构显示不正确？

A: 请检查原始数据是否包含"层号"和"父物料号"字段，系统需要这些字段来构建树结构。

### Q2: 计算结果数量为0？

A: 请检查是否为叶子节点（没有子节点的节点）配置了发运信息。只有配置了发运信息的节点才会参与计算。

### Q3: 导出的Excel文件乱码？

A: 请确保使用UTF-8编码保存文件。系统默认使用UTF-8-BOM编码，兼容性更好。

---

## 许可证

本项目基于 [MIT License](LICENSE) 开源。

---

## 当前版本

**v2.8.2** (2026-12-01)

- 发运主体定义新增「导出 JSON / 导入 JSON」（与 config/entity_definition.json 同构，便于备份/迁移）
- 修复 CSV 导出导入时 `= + - @` 开头文本被多加单引号的问题
- v2.8.1 的同物料批量套用与发运主体重复代码修复见 [CHANGELOG.md](CHANGELOG.md)

---

## 联系方式

- 项目负责人：WJH
- 创建日期：2026-06-06
