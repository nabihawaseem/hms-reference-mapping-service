# API Reference

Base path: `/v1`

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/v1/health` | Service health |
| `POST` | `/v1/map` | Map one description |
| `POST` | `/v1/map-batch` | Map multiple rows |

No authentication is required.

## `GET /v1/health`

Response:

```json
{
  "status": "ok"
}
```

## `POST /v1/map`

Request:

```json
{
  "description": "MENS 3PK CREW SOCKS BLACK"
}
```

Response:

```json
{
  "input_description": "MENS 3PK CREW SOCKS BLACK",
  "normalized_description": "MENS 3PK CREW BLACK",
  "status": "review",
  "best_match": {
    "proxy_code": "PX-001234",
    "proxy_description": "MENS 3PK CREW SOCKS WHITE",
    "confidence": 0.83,
    "decision_stage": "family_match"
  },
  "top_candidates": [
    {
      "proxy_id": 1234,
      "proxy_code": "PX-001234",
      "proxy_description": "MENS 3PK CREW SOCKS WHITE",
      "score": 0.83
    },
    {
      "proxy_id": 1111,
      "proxy_code": "PX-001111",
      "proxy_description": "MENS 3PK ANKLE SOCKS WHITE",
      "score": 0.79
    },
    {
      "proxy_id": 1099,
      "proxy_code": "PX-001099",
      "proxy_description": "MENS 3PK TRAINER SOCKS WHITE",
      "score": 0.76
    }
  ],
  "diagnostics": {
    "parser": {},
    "matching": {},
    "proxy_cache": {}
  }
}
```

`status` values:

- `matched`
- `review`
- `no_match`

## `POST /v1/map-batch`

Request:

```json
{
  "rows": [
    {"id": "row_1", "description": "MENS 3PK CREW SOCKS BLACK"},
    {"id": "row_2", "description": "MENS 3PK ANKLE SOCKS WHITE"}
  ]
}
```

Response:

```json
[
  {
    "id": "row_1",
    "input_description": "MENS 3PK CREW SOCKS BLACK",
    "normalized_description": "MENS 3PK CREW BLACK",
    "status": "review",
    "best_match": {
      "proxy_code": "PX-001234",
      "proxy_description": "MENS 3PK CREW SOCKS WHITE",
      "confidence": 0.83,
      "decision_stage": "family_match"
    },
    "top_candidates": [
      {
        "proxy_id": 1234,
        "proxy_code": "PX-001234",
        "proxy_description": "MENS 3PK CREW SOCKS WHITE",
        "score": 0.83
      }
    ],
    "diagnostics": {}
  }
]
```

## Errors

### Empty description

`POST /v1/map` and `POST /v1/map-batch` return `400` when description is empty/whitespace.

Example:

```json
{
  "detail": {
    "error_code": "invalid_description",
    "message": "description must not be empty"
  }
}
```
