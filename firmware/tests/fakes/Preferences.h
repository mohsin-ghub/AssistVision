#pragma once

#include <cstddef>
#include <cstring>
#include <map>
#include <string>
#include <vector>

enum PreferenceType { PT_INVALID, PT_BLOB, PT_STR };

namespace fake_nvs {
struct Entry {
  PreferenceType type;
  std::vector<unsigned char> bytes;
};

inline std::map<std::string, std::map<std::string, Entry>> namespaces;
inline bool failOpen = false;
inline bool failRead = false;
inline bool failWrite = false;
inline unsigned writes = 0;
}

class Preferences {
 public:
  bool begin(const char *name, bool readOnly = false) {
    if (fake_nvs::failOpen || (readOnly && !fake_nvs::namespaces.count(name))) return false;
    entries = &fake_nvs::namespaces[name];
    writable = !readOnly;
    return true;
  }

  PreferenceType getType(const char *key) const {
    const auto entry = entries->find(key);
    return entry == entries->end() ? PT_INVALID : entry->second.type;
  }

  size_t getBytesLength(const char *key) const {
    return getType(key) == PT_BLOB ? entries->at(key).bytes.size() : 0;
  }

  size_t getBytes(const char *key, void *buffer, size_t capacity) const {
    const size_t length = getBytesLength(key);
    if (fake_nvs::failRead || !length || length > capacity) return 0;
    std::memcpy(buffer, entries->at(key).bytes.data(), length);
    return length;
  }

  size_t putBytes(const char *key, const void *buffer, size_t length) {
    if (!writable || fake_nvs::failWrite) return 0;
    const auto *bytes = static_cast<const unsigned char *>(buffer);
    (*entries)[key] = {PT_BLOB, {bytes, bytes + length}};
    ++fake_nvs::writes;
    return length;
  }

  bool remove(const char *key) {
    return writable && entries->erase(key) == 1;
  }

 private:
  std::map<std::string, fake_nvs::Entry> *entries = nullptr;
  bool writable = false;
};
