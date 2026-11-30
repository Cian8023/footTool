# 桌面勾选清单便签

一个零第三方依赖的 Windows 桌面便签：右侧是带勾选框的待办清单，勾选后自动加删除线并移到下方；已完成条目只保留最近 N 条。支持窗口置顶、收起成小方块、拖动与位置记忆。

## 特性

- 纯 Python 标准库（`ctypes` 调 Win32 API），**无需 pip install**
- 多条便签：新建 / 重命名 / 删除 / 列表切换
- 右侧清单：输入框回车添加事项；点左侧方框勾选；点行尾 `✕` 删除该行
- 勾选自动加删除线并移到列表下方，已完成仅保留最近 10 条（可配）
- 窗口置顶开关、收起/展开、拖动（含边界限制）、松手自动保存位置
- 纯文本 `.txt` 持久化：勾选/添加即时保存 + 定时兜底 + 退出保存

## 运行

需要 Windows + Python 3（[下载](https://www.python.org/downloads/)，安装时勾选 Add Python to PATH）。

```bat
pythonw sticky_note.py      :: 无控制台窗口（推荐）
```

或直接双击 `启动便签.bat`（自动查找 Python，找不到时给出提示）。

## 配置（无需改源码）

优先级：**环境变量 > `config.json` > 内置默认值**。

1. 复制 `config.example.json` 为 `config.json`
2. 编辑需要改的项（所有项都可省略，未配置项用内置默认值）
3. 重启便签生效

`config.example.json` 内每个分区都有 `_注释`/`_说明` 字段解释用途与占位符含义。

### 常用配置项

| 配置项 | 说明 | 默认值 |
|---|---|---|
| `app.data_dir` | 便签数据目录（相对路径按脚本目录解析，支持 `~`/绝对路径） | `notes` |
| `app.window_title` | 窗口标题 | `便签` |
| `app.font_family` | 字体名 | `Microsoft YaHei UI` |
| `app.autosave_ms` | 兜底保存间隔（毫秒） | `30000` |
| `app.screen_keep_px` | 拖动时窗口至少保留的可见像素 | `40` |
| `layout.done_keep` | 已完成条目最多保留条数 | `10` |
| `layout.item_height` | 清单行高（点击定位依据） | `24` |
| `texts.*` | 所有界面文案，支持 `{name}`/`{done}`/`{total}` 占位符 | 见示例 |

### 环境变量覆盖

| 环境变量 | 对应配置项 |
|---|---|
| `STICKYNOTE_CONFIG` | 指定配置文件路径（默认脚本目录的 `config.json`） |
| `STICKYNOTE_PYTHON` | 启动 bat 时指定 pythonw.exe 路径 |
| `STICKYNOTE_DATA_DIR` | `app.data_dir` |
| `STICKYNOTE_FONT` | `app.font_family` |
| `STICKYNOTE_WINDOW_TITLE` | `app.window_title` |
| `STICKYNOTE_NOTE_PREFIX` | `app.note_name_prefix` |
| `STICKYNOTE_AUTOSAVE_MS` | `app.autosave_ms` |
| `STICKYNOTE_ALWAYS_ON_TOP` | `app.always_on_top`（`1/true/yes/on`） |
| `STICKYNOTE_DONE_KEEP` | `layout.done_keep` |

示例：

```bat
set STICKYNOTE_DATA_DIR=D:\my-notes
set STICKYNOTE_DONE_KEEP=20
pythonw sticky_note.py
```

## 数据存储

默认在脚本同目录的 `notes/`：每条便签一个 `.txt`，`state.txt` 保存窗口位置/置顶/展开状态。该目录已加入 `.gitignore`，个人数据不会随仓库分发。

清单数据格式（人类可读）：

```
[ ] 未完成事项
[x] 已完成事项（带删除线显示在下方）
```

老版本纯文本便签（无前缀）会被识别为未完成事项，不会丢失。

## 白盒测试

项目自带纯标准库测试套件（45 个用例，覆盖配置层/数据层/业务逻辑/边界）：

```bat
python -m unittest discover -s tests -v
```

无需安装 pytest，无需启动 GUI。测试范围与结果见 `tests/TEST_REPORT.md`。

## 目录结构

```
sticky_note.py          主程序（唯一源码）
启动便签.bat            Windows 启动器
config.example.json     示例配置（复制到 config.json 生效）
.gitignore              排除个人数据与缓存
README.md               本说明
tests/                  白盒测试套件 + 测试报告
notes/                  运行时数据（首次启动自动创建，不入库）
```

## 许可

MIT
