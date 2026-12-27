# RSI's Star Citizen telemetry schema (#689)

These files are Roberts Space Industries' (RSI), not Tycho's. They are under RSI's
**Star Citizen Developer Terms and Licence** (`LICENSE` here), not Tycho's Apache-2.0:
use them only for Star Citizen, and only in tools that stay free (sections 1 and 2).
The maintainer accepted those terms on 27 December 2026.

- `proto/sc/game/telemetry/v1/api.proto` and `types.proto`: unchanged copies from
  https://github.com/cig-oss/starcitizen-sdk, `crates/sc-telemetry-proto/proto/`,
  SDK 5.0.0.
- `api_pb2.py(i)` and `types_pb2.py(i)`: made from them by protoc (grpcio-tools 1.86.1,
  protobuf 7.35.1 code), with one change: `api_pb2` imports `types_pb2` from this package.
  Ruff and pyright skip this folder.

To make them again after an SDK update, from the repo root:

```
uvx --from grpcio-tools==1.86.1 python -m grpc_tools.protoc \
  -I src/tycho/games/star_citizen/rsi_telemetry/proto --python_out=out --pyi_out=out \
  src/tycho/games/star_citizen/rsi_telemetry/proto/sc/game/telemetry/v1/*.proto
```

then copy `out/sc/game/telemetry/v1/*` here and change the `from sc.game.telemetry.v1
import types_pb2` line to `from tycho.games.star_citizen.rsi_telemetry import types_pb2`.
RSI may retire fields; Tycho stops reading a retired one (section 6).
