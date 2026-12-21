import threading
import time
from loguru import logger
import datetime


# Глобальный объект кэша, доступный всем модулям
GLOBAL_CACHE = {
    "users": {},
    "admins": {},
    "teachers": {},
    "snapshots": {},
    "schedule": {},
    "groups": {},
    "rooms": {},
    "qrs": {},
    "last_update": None
}

GLOBAL_LOCK = threading.Lock()


class CacheEngine:
    def __init__(self, cache_ttl=1800):
        self.cache_ttl = cache_ttl
        self.memory_cache = {}  
        self.lock = threading.Lock()
        self.clean_timer = 1800 # 30 min
        logger.success("[OK] CacheEngine init")

    def set_global(self, category, data):
        with GLOBAL_LOCK:
            if category in GLOBAL_CACHE:
                GLOBAL_CACHE[category] = data
                GLOBAL_CACHE["last_update"] = datetime.datetime.now()
                # logger.debug(f"Категория {category} обновлена в глобальном кэше")

    def get_global(self, category):
        with GLOBAL_LOCK:
            return GLOBAL_CACHE.get(category)

    def set_memory(self, key, data):
        with self.lock:
            self.memory_cache[key] = {
                "data": data,
                "access_time": time.time()
            }

    def get_memory(self, key):
        with self.lock:
            if key in self.memory_cache:
                self.memory_cache[key]["access_time"] = time.time()
                return self.memory_cache[key]["data"]
        return None

    def cleanup_cache(self):
        with self.lock:
            current_time = time.time()
            keys_to_delete = []
            
            for k, v in self.memory_cache.items():
                if current_time - v["access_time"] > self.cache_ttl:
                    keys_to_delete.append(k)
                    
            for k in keys_to_delete:
                del self.memory_cache[k]
                
            if keys_to_delete:
                logger.info(f"Сборщик мусора: удалено {len(keys_to_delete)} устаревших записей аналитики.")


    def start_worker(self):
        def run():
            while True:
                self.cleanup_cache()
                time.sleep(self.clean_timer)

        threading.Thread(target=run, daemon=True).start()
        logger.success(f"[OK] Background cache trash cleaner worker start. Clean cache every: {self.clean_timer} minute")


cache_manager = CacheEngine()

cache_manager.start_worker()