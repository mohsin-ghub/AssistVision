#include "../AssistVision_Firmware/jpeg_upload.h"

#include <cassert>

namespace {

struct Transport {
  uint8_t jpeg[jpeg_upload::CHUNK_BYTES * 2 + 9] = {};
  unsigned opens = 0, writes = 0, reads = 0;
  size_t sent = 0;
  bool ready = true;
  bool canOpen = true;
  bool changeAfterOpen = false;
  bool changeAfterWrite = false;
  bool changeAfterResponse = false;
  bool shortWrite = false;
  int response = 201;

  int upload() {
    return jpeg_upload::sendOnce(jpeg, sizeof(jpeg), [this] { return ready; },
      [this](size_t bytes) {
        ++opens;
        assert(bytes == sizeof(jpeg));
        if (changeAfterOpen) ready = false;
        return canOpen;
      },
      [this](const uint8_t *data, size_t bytes) {
        ++writes;
        assert(data == jpeg + sent && bytes <= jpeg_upload::CHUNK_BYTES && bytes <= sizeof(jpeg) - sent);
        sent += bytes;
        if (changeAfterWrite) ready = false;
        return static_cast<int>(bytes) - (shortWrite ? 1 : 0);
      },
      [this]() {
        ++reads;
        assert(sent == sizeof(jpeg));
        if (changeAfterResponse) ready = false;
        return response;
      });
  }
};

}  // namespace

int main() {
  Transport success;
  assert(success.upload() == 201 && success.opens == 1 && success.writes == 3 && success.reads == 1);

  Transport unavailable;
  unavailable.ready = false;
  assert(unavailable.upload() == 0 && unavailable.opens == 0);

  Transport refused;
  refused.canOpen = false;
  assert(refused.upload() == 0 && refused.opens == 1 && refused.writes == 0 && refused.reads == 0);

  Transport switchedBeforeBody;
  switchedBeforeBody.changeAfterOpen = true;
  assert(switchedBeforeBody.upload() == 0 && switchedBeforeBody.opens == 1 && switchedBeforeBody.writes == 0);

  Transport switchedMidBody;
  switchedMidBody.changeAfterWrite = true;
  assert(switchedMidBody.upload() == 0 && switchedMidBody.opens == 1 && switchedMidBody.writes == 1 && switchedMidBody.reads == 0);

  Transport shortWrite;
  shortWrite.shortWrite = true;
  assert(shortWrite.upload() == 0 && shortWrite.opens == 1 && shortWrite.writes == 1 && shortWrite.reads == 0);

  Transport noResponse;
  noResponse.response = 0;
  assert(noResponse.upload() == 0 && noResponse.opens == 1 && noResponse.writes == 3 && noResponse.reads == 1);

  Transport switchedAfterResponse;
  switchedAfterResponse.changeAfterResponse = true;
  assert(switchedAfterResponse.upload() == 0 && switchedAfterResponse.opens == 1 && switchedAfterResponse.reads == 1);

  Transport rejected;
  rejected.response = 401;
  assert(rejected.upload() == 401 && rejected.opens == 1 && rejected.reads == 1);
}
