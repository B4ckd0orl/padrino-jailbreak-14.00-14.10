# AniketosHEN 14.00 source build (2026-12-19)

- Upstream checkout: `xS3Cx/AniketosHEN`, commit
  `029bca4d67d3f27760f1c92a2c00ea556ff95a26` (`v0.04w` base, dirty with patch
  `AniketosHEN-source-1400.patch`).
- Toolchain: PS5 payload SDK built locally at `/tmp/opencode/ps5sdk` from
  `Console-Research/ps5-sdk`; its `target/lib/crt1.o` has the 14.00
  `__kernel_init` case (`cmp 0x14000000`). The prebuilt
  `ps5-payload-dev.tar.gz` v0.41.1 SDK `crt1.o` only has the 13.60 case and
  produces payloads that exit before `main` on 14.00.
- SDK homebrew support: `target/user/homebrew` (curl/OpenSSL/libpsl/zstd/zlib
  headers + static libs, `etc/ca-bundle.crt`) copied from the pacbrew
  `v0.41.1` `ps5-payload-dev.tar.gz` release asset.
- Build commands:
  ```sh
  PS5_PAYLOAD_SDK=/tmp/opencode/ps5sdk BUILD_TYPE=Release JOBS=$(nproc) \
    scripts/build.sh --skip-dependency-sync --skip-unpacker
  PS5_PAYLOAD_SDK=/tmp/opencode/ps5sdk \
    cmake --build build --target AniketosHEN -j$(nproc)
  ```
- Source changes (see patch):
  - `source/CMakeLists.txt`: suppress Clang 23 `-Wc2y-extensions` and
    `-Wdeprecated-literal-operator` errors.
  - `source/libhijacker/include/util.hpp`: literal operator syntax fix
    (`operator""_sv`).
  - `source/libhijacker/source/offsets.cpp`: add 14.00–14.23 and missing
    12.x/13.x allproc/security/qa/utoken/root_vnode cases from the PS5 SDK
    kernel table.
  - `source/bootstrapper/source/bootstrap_safety.cpp`: raise
    `kKstuffMaxFirmware` to `0x14230000`.
  - `source/libonion_elfldr/source/elfldr.c`: backport stock v0.28 spawn
    (`kernel_dynlib_entry_addr(pid,1)+15` breakpoint, heap `-1`, eboot
    `main_offset` 58/63 by firmware) with local `pt_breakat_local` helper.
- Outputs and SHA-1 in `SHA1SUMS` / `bootstrapper.elf.sha1`.
- Verified live on PS5 14.00 by sending `bootstrapper.elf` to stock v0.28
  socksrv TCP 9021; see `../../evidence/14.00-aniketoshen-rebuilt-reload-*.log`.
