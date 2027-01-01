# JSON 导出功能使用说明

本项目按联系人导出 JSON：把同一个人在 QQ、微信等平台上的私聊记录聚合到单个文件中，并使用精简、面向阅读和二次分析的结构。

## 导出入口

### 网页入口

1. 启动系统后访问 `http://localhost:5000/export`。
2. 选择平台范围：
   - `所有平台`：按同一人聚合 QQ 与微信的私聊记录。
   - `仅微信`：只导出微信私聊记录。
   - `仅 QQ`：只导出 QQ 私聊记录。
3. 保持默认阈值 `200`，或按需调整。
4. 设置输出目录，默认是项目根目录下的 `exports`。
5. 点击 `批量导出候选用户`。

### API 入口

#### 查看候选用户

```http
GET /api/export/candidates?platform=all&min_messages=200
```

参数：

- `platform`：`all`、`wechat` 或 `qq`，默认 `all`。
- `min_messages`：消息阈值，默认 `200`。

#### 批量导出

```http
POST /api/export/json
Content-Type: application/json

{
  "platform": "all",
  "min_messages": 200,
  "output_dir": "exports"
}
```

#### 导出单个人

```http
POST /api/export/json
Content-Type: application/json

{
  "person_key": "张三",
  "platform": "all",
  "min_messages": 200,
  "output_dir": "exports"
}
```

`person_key` 对应候选接口返回的 `person_key`。

## 默认筛选规则

导出功能默认只包含满足以下条件的用户：

1. 只导出私聊记录，数据库字段 `chat_type` 必须为 `private`。
2. 按 `real_name` 聚合；如果 `real_name` 为空，则使用 `nickname`；如果仍为空，则使用 `identifier`。
3. 同一个人的所有平台私聊总消息数大于 `200`，或者任意单个平台私聊消息数大于 `200`。
4. 群聊不会被导出。

## 文件命名规则

每个人生成一个 JSON 文件：

1. 文件名优先使用 `real_name`。
2. 如果没有 `real_name`，使用 `nickname`。
3. 如果两者都没有，使用导出中的显示名或 `person_key`。
4. 文件名中的非法字符会被替换为 `_`。
5. 如果文件名重复，会自动追加 `_2`、`_3` 等后缀。

例如：

```text
exports/
├── 张三.json
├── 李四.json
├── 王五_2.json
└── index.json
```

## JSON 结构

当前导出结构版本为 `2.0`。核心原则：

- 顶层只保留元信息、会话摘要、参与者和消息列表。
- 每条消息不再重复携带联系人对象、数据库用户 ID、聊天类型和完整 `raw_data`。
- 每条消息用 `sender` 明确标识发送者：`me` 表示我发送，`contact` 表示对方发送。
- 微信优先通过原始 `isSend` 判断发送方向；QQ 等平台使用 `sender_id` 与联系人标识的关系判断。
- `source_id` 只保留原平台消息 ID 或本地消息 ID，便于必要时追踪来源，但不输出庞大的原始数据。

单个联系人 JSON 文件结构如下：

```json
{
  "schema_version": "2.0",
  "metadata": {
    "exported_at": "2026-05-13T12:00:00",
    "source": "ChatHistory Analyze",
    "options": {
      "platform": "all",
      "min_messages": 200,
      "chat_type": "private",
      "aggregation_key": "real_name_or_nickname_or_identifier"
    }
  },
  "conversation": {
    "type": "private",
    "with": {
      "key": "张三",
      "display_name": "张三",
      "file_name_basis": "real_name",
      "identities": [
        {
          "platform": "wechat",
          "identifier": "wxid_xxx",
          "name": "张三",
          "real_name": "张三",
          "nickname": "三三",
          "message_count": 434,
          "time_range": {
            "start": "2024-01-01 08:00:00",
            "end": "2024-12-31 22:00:00"
          }
        }
      ]
    },
    "message_count": 1234,
    "platforms": {
      "qq": 800,
      "wechat": 434
    },
    "time_range": {
      "start": "2024-01-01 08:00:00",
      "end": "2024-12-31 22:00:00"
    },
    "sender_counts": {
      "contact": 700,
      "me": 534
    }
  },
  "participants": {
    "me": {
      "role": "me",
      "display_name": "我"
    },
    "contact": {
      "role": "contact",
      "display_name": "张三",
      "identities": []
    }
  },
  "messages": [
    {
      "time": "2026-05-06 22:54:09",
      "platform": "wechat",
      "sender": "contact",
      "sender_name": "张三",
      "type": "text",
      "text": "我通过了你的朋友验证请求，现在我们可以开始聊天了",
      "source_id": "333125395553911880"
    },
    {
      "time": "2026-05-06 22:55:05",
      "platform": "wechat",
      "sender": "me",
      "sender_name": "我",
      "type": "text",
      "text": "好的"
    }
  ]
}
```

## 消息字段说明

- `time`：消息时间。
- `platform`：消息来源平台，例如 `wechat` 或 `qq`。
- `sender`：发送者角色，固定为 `me` 或 `contact`。
- `sender_name`：发送者显示名。
- `type`：标准化消息类型，例如 `text`、`image`、`voice`。
- `text`：消息文本或可读内容。
- `source_id`：可选字段，原平台消息 ID 或导入来源中的本地 ID。

## 导出索引

批量导出会额外生成 `index.json`，包含本次导出的文件清单、输出目录、阈值、平台范围等信息。
