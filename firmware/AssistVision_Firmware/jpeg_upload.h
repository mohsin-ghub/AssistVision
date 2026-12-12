#pragma once

#include <cstddef>
#include <cstdint>

namespace jpeg_upload {

constexpr size_t CHUNK_BYTES = 4096;

// Open one POST and write slices of the existing frame. Never reopen or resend
// after a short write or a missing response: the server might have saved it.
template<typename Ready, typename Open, typename Write, typename ReadStatus>
int sendOnce(const uint8_t *jpeg, size_t bytes, Ready ready, Open open, Write write, ReadStatus readStatus) {
  if (!ready() || !open(bytes)) return 0;
  for (size_t sent = 0; sent < bytes;) {
    const size_t left = bytes - sent;
    const size_t chunk = left < CHUNK_BYTES ? left : CHUNK_BYTES;
    if (!ready() || write(jpeg + sent, chunk) != static_cast<int>(chunk)) return 0;
    sent += chunk;
  }
  if (!ready()) return 0;
  const int status = readStatus();
  return ready() ? status : 0;
}

}  // namespace jpeg_upload
