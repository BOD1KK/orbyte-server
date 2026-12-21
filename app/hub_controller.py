from loguru import logger
from config_manager import config
import socket
import struct
import threading
import time

# --- КОНСТАНТЫ ПРОТОКОЛА ---
# Транспортные типы пакетов UDP
PKT_PING_REQ    = 0x01
PKT_RS485_REQ   = 0x02
PKT_STATS_REQ   = 0x03

# Команды шлюза
gate_ping_cmd = 0x01
gate_rs485_cmd = 0x02
gate_state_cmd = 0x03

# Команды турникета
CMD_FACE_TRIG = 0x01
CMD_OPEN_GATE = 0x02
CMD_BLOCK_GATE = 0x03
CMD_PASS_SUCCESS = 0x04
CMD_PASS_NOT_COMPLETED = 0x05
CMD_RFID_READ = 0x06
CMD_DB_UPDATE = 0x07 
CMD_POLL_EVENTS = 0x08


class BuildMsg:
    def __init__(self):
        logger.info("Hub controller message builder initialized.")
    
    @staticmethod
    def calculate_crc16(data: bytes) -> int:
        crc = 0xFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 0x0001:
                    crc >>= 1
                    crc ^= 0xA001
                else:
                    crc >>= 1
        return crc

    @staticmethod
    def build_packet(pkt_type, start_byte, device_id, command, data_length, event_id, payload):
        # Гарантируем точные размеры буферов
        padded_payload = payload.ljust(64, b'\x00')[:64]
        padded_event_id = event_id.ljust(32, b'\x00')[:32]

        # 1. Упаковывовка тело фрейма до счета контрольной суммы (101 байт): B B B H 32s 64s
        frame_without_crc = struct.pack('<BBB H 32s 64s', 
                                        start_byte, device_id, command, data_length, 
                                        padded_event_id, padded_payload)

        # 2. Вычисление CRC16 для собранных данных
        crc16 = BuildMsg.calculate_crc16(frame_without_crc)
    
        # 3. Присоединение рассчитанныхх CRC (2 байта, формат '<H' - Little Endian)
        frame = frame_without_crc + struct.pack('<H', crc16)

        # Оборачиваем в транспортный UDP-пакеттт
        return config.hub_key + bytes([pkt_type]) + frame

    @staticmethod
    def parse_response_frame(frame_bytes: bytes):
        expected_size = 1 + 1 + 1 + 2 + 32 + 64 + 2  # 103 байта
        if not frame_bytes or len(frame_bytes) < expected_size:
            return None

        try:
            start_byte, device_id, command, data_length, event_hash, payload, crc16 = struct.unpack('<BBB H 32s 64s H', frame_bytes[:expected_size])
            
            # Проверяем CRC16 (считаем по байтам без последних 2 байт самого CRC)
            body_to_check = frame_bytes[:expected_size - 2]
            calculated_crc = BuildMsg.calculate_crc16(body_to_check)

            if calculated_crc != crc16:
                logger.warning(f"⚠️ Несоответствие CRC16! Получено: 0x{crc16:04X}, Рассчитано: 0x{calculated_crc:04X}")
                return None

            return {
                "start_byte": start_byte,
                "device_id": device_id,
                "command": command,
                "data_length": data_length,
                "event_hash": event_hash,
                "payload": payload[:data_length],  
                "raw_payload": payload,           
                "crc16": crc16,
                "is_valid": True
            }
        except Exception as e:
            logger.error(f"Ошибка распаковки структуры пакета RS485: {e}")
            return None


class GatewayManager:
    def __init__(self, on_event_callback):
        self.ip = config.hub_addr
        self.port = config.hub_port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(config.hub_timeout_ms / 1000.0)
        
        self.lock = threading.Lock()
        
        self.is_running = False
        self.gateway_is_online = False
        self.turn_is_online = False
        self.turn_status = None
        self.rtt_ms = 0.0
        self.stats = {}
        self.on_event_callback = on_event_callback

        self.turn_status = "UNKNOWN"
        
        # Словарь соответствия кодов команд турникета их текстовым описаниям
        self.STATUS_MESSAGES = {
            0xFE: "WAIT",              # Ожидание
            0x01: "FACE_RECOGNIZE_TRIG",      # Запрос распознавания лица
            0x02: "GATE_OPEN",                   # Проход открыт
            0x03: "GATE_BLOCKED",                # Проход заблокирован
            0x04: "PASS_SUCCESS",                # Проход успешно завершен
            0x05: "PASS_NOT_COMPLETED",          # Проход не завершен (не успел пройти)
            0x06: "RFID_READ",                   # Чтение RFID карты
            0x07: "DB_UPDATE",                   # Обновление базы данных
            0x08: "POLL_EVENTS"                  # Опрос событий
        }

    def _update_turn_status(self, command_code: int):
        """Централизованное обновление статуса турникета по коду команды."""
        self.turn_status = self.STATUS_MESSAGES.get(command_code, f"UNKNOWN_CMD_{command_code}")

    def send_and_receive(self, packet):
        """Потокобезопасная отправка и получение данных"""
        with self.lock:
            try:
                self.sock.sendto(packet, (self.ip, self.port))
                
                data, addr = self.sock.recvfrom(550)
                if len(data) >= 5 and data[:4] == config.hub_key:
                    resp_type = data[4]
                    resp_frame = data[5:]
                   # logger.success(f'response: {resp_type, resp_frame}')
                    return resp_type, resp_frame
                else:
                    logger.warning(f"[{self.ip}] Invalid key or packet.")
                    return None, "Invalid key or packet."
                    
            except socket.timeout:
                logger.warning(f"[{self.ip}] timeout.")
                return None, "timeout."
            except Exception as e:
                logger.error(f"[{self.ip}] socket error: {e}")
                return None, "socket error"

    def _polling_worker(self):
        logger.success(f"[OK] Gateway polling worker started for {self.ip}:{self.port}")
        tick = 0 
        
        while self.is_running:
            
            pkt = BuildMsg.build_packet(pkt_type=gate_rs485_cmd, start_byte=0xAA, device_id=config.turn_id, command=0x00, data_length=0, event_id=b'\x00'*32, payload=b'\x00'*64)
            start_time = time.perf_counter()
            r_type, r_frame = self.send_and_receive(pkt)
            end_time = time.perf_counter()
            
            if r_type == 0x81:
                self.gateway_is_online = True
                self.rtt_ms = (end_time - start_time) * 1000
                #logger.success(f"[{self.ip}] gateway online. time response: {self.rtt_ms}")
                
            elif r_type == 0xE2:
                self.gateway_is_online = True
                self.turn_is_online = False
                self.rtt_ms = (end_time - start_time) * 1000
             
            elif r_type == 0x82:
                self.gateway_is_online = True
                self.turn_is_online = True
                self.rtt_ms = (end_time - start_time) * 1000
                data = BuildMsg.parse_response_frame(r_frame)
                if data:
                    turn_reply_cmd = data.get('command')
                    self._update_turn_status(turn_reply_cmd)
                    logger.info(f'turnslite reply command: {self.turn_status}')

                    self._update_turn_status(turn_reply_cmd)
                    self.on_event_callback(cmd='upd_status')

                    if turn_reply_cmd == 1:
                        self.turn_status = "face recognize"
                        self.on_event_callback(cmd='verify')
                    elif turn_reply_cmd == 6:
                        logger.info(f"command: {turn_reply_cmd}. RFID frame: {data.get('payload').hex().upper()}")
                        # 1. Превращаем в HEX-строку заглавными буквами
                        rfid_hex = data.get('payload').hex().upper()
                        self.on_event_callback(cmd='upd_status')
                        self.on_event_callback(cmd='verify-rfid', payload=rfid_hex)
                        
            else: 
                self.gateway_is_online = False
                self.turn_is_online = False
                self.on_event_callback(cmd='upd_status')
            time.sleep(config.hub_polling_ms)
            

    def start_polling(self):
        if not self.is_running:
            self.is_running = True
            threading.Thread(target=self._polling_worker, daemon=True).start()

    def stop_polling(self):
        self.is_running = False
        try:
            self.sock.close()
        except:
            pass

    def send_rs485_command(self, pkt_type=gate_rs485_cmd, start_byte=0xAA, device_id=0x01, command=0x00, event_id=b'\x00'*32, payload=b'\x00'*64):
        if not self.gateway_is_online or not self.turn_is_online:
            logger.error("Попытка отправить команду, но шлюз оффлайн.")
            return False, "offline"
            
        data_length = len(payload)
        padded_payload = payload.ljust(64, b'\x00')
        
        pkt = BuildMsg.build_packet(pkt_type, start_byte, device_id, command, data_length, event_id, padded_payload)
        r_type, r_frame = self.send_and_receive(pkt)
        
        if r_type == 0x82:
            parsed_frame = BuildMsg.parse_response_frame(r_frame)
            logger.info("✅ Ответ от турникета получен")
            self._update_turn_status(parsed_frame.get('command'))
            return True, parsed_frame
        elif r_type == 0xE3:
            logger.warning("❌ Очередь заблокирована (BUSY)")
            return False, "busy"
        elif r_type is False:
            return False, "invalid-packet"
        elif r_frame is False:
            return False, "timeout"
        
        return False, "error-socket"