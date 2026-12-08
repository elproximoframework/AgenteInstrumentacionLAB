import time
import logging
import serial

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("GPT9803")

class GPT9803Error(Exception):
    """Base exception for GPT9803 errors."""
    pass

class GPT9803ConnectionError(GPT9803Error):
    """Exception raised when connection fails."""
    pass

class GPT9803ValidationError(GPT9803Error):
    """Exception raised for invalid parameters."""
    pass

class GPT9803TimeoutError(GPT9803Error):
    """Exception raised on communication timeouts."""
    pass

class GPT9803DeviceError(GPT9803Error):
    """Exception raised when the device reports an internal error."""
    pass


class GPT9803:
    """
    Driver class for remote control of GW Instek GPT-9800/9900 Series Safety Testers
    (specifically designed for GPT-9803, but compatible with other models).
    Uses serial RS-232C or Virtual COM port over USB.
    """

    def __init__(self, port, baudrate=9600, timeout=2.0):
        """
        Initialize the driver parameters.
        
        :param port: COM port name (e.g., 'COM3' on Windows or '/dev/ttyUSB0' on Linux)
        :param baudrate: Connection speed (default 9600)
        :param timeout: Serial read timeout in seconds
        """
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.ser = None
        self._is_connected = False
        self.device_model = ""

    def connect(self):
        """
        Establishes connection with the instrument.
        Sends *IDN? to verify the device is in the GW Instek family.
        
        :raises GPT9803ConnectionError: If serial port cannot be opened.
        :raises GPT9803DeviceError: If device identification fails.
        """
        if self._is_connected:
            logger.warning("Already connected to %s", self.port)
            return

        logger.info("Connecting to safety tester on port %s (%d bps)...", self.port, self.baudrate)
        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=self.timeout,
                write_timeout=self.timeout
            )
            self._is_connected = True
            
            # Wait for serial port line to stabilize
            time.sleep(0.5)
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            
            # Note: Device automatically enters Remote (RMT) mode upon receiving any command
            # Identify the device
            idn = self.query("*IDN?")
            logger.info("Connected device: %s", idn)
            
            # Accept both manufacturer-first and model-first identification replies.
            parts = idn.split(",")
            self.device_model = parts[1].strip() if len(parts) >= 2 else idn
            if "GPT-" not in self.device_model:
                self.device_model = parts[0].strip()
                
            if "GPT-" not in self.device_model:
                self.disconnect()
                raise GPT9803DeviceError(f"Device does not seem to be a GW Instek safety tester: {idn}")
                
        except serial.SerialException as e:
            self._is_connected = False
            self.ser = None
            raise GPT9803ConnectionError(f"Could not open serial port {self.port}: {e}")

    def disconnect(self):
        """
        Closes the connection. Puts the instrument back in Local mode programmatically.
        """
        if self.ser and self.ser.is_open:
            try:
                # Terminate remote session programmatically to return the device to Local mode
                self._write("*RMTOFF")
            except Exception as e:
                logger.error("Error sending *RMTOFF during disconnect: %s", e)
            finally:
                self.ser.close()
                logger.info("Disconnected from port %s", self.port)
        
        self.ser = None
        self._is_connected = False

    def _write(self, command):
        """
        Helper method to write a command to the serial port.
        Automatically appends the required \n line feed terminator.
        """
        if not self._is_connected or not self.ser:
            raise GPT9803ConnectionError("Not connected to the instrument.")
            
        full_command = f"{command}\n".encode("ascii")
        try:
            self.ser.write(full_command)
            logger.debug("Sent command: %r", command)
        except serial.SerialTimeoutException as e:
            raise GPT9803TimeoutError(f"Write timeout for command {command!r}: {e}")
        except serial.SerialException as e:
            raise GPT9803ConnectionError(f"Error writing command {command!r}: {e}")

    def _readline(self):
        """
        Helper method to read a single line from the serial port.
        """
        if not self._is_connected or not self.ser:
            raise GPT9803ConnectionError("Not connected to the instrument.")
            
        try:
            line_bytes = self.ser.readline()
            if not line_bytes:
                raise GPT9803TimeoutError("Read timeout from instrument.")
            line = line_bytes.decode("ascii").strip()
            logger.debug("Received response: %r", line)
            return line
        except serial.SerialException as e:
            raise GPT9803ConnectionError(f"Error reading from instrument: {e}")

    def query(self, command):
        """
        Sends a query command and returns the response.
        
        :param command: Command string (e.g. '*IDN?')
        :return: Response string from the instrument.
        """
        if not command.endswith("?"):
            command += "?"
            
        self.ser.reset_input_buffer()
        self._write(command)
        return self._readline()

    def check_errors(self):
        """
        Queries the device for any errors in its queue.
        
        :raises GPT9803DeviceError: If the device reports a command/hardware error.
        """
        err_response = self.query("SYSTem:ERRor?")
        if not err_response.startswith('0,'):
            logger.error("Device error: %s", err_response)
            raise GPT9803DeviceError(f"Device error returned: {err_response}")

    # ==========================================
    # 1. SYSTEM COMMANDS
    # ==========================================

    def set_lcd_contrast(self, contrast):
        """Sets the contrast of the LCD display (1 to 8)."""
        if not (1 <= contrast <= 8):
            raise GPT9803ValidationError("Contrast must be between 1 (low) and 8 (bright).")
        self._write(f"SYSTem:LCD:CONTrast {contrast}")
        self.check_errors()

    def set_lcd_brightness(self, brightness):
        """Sets the brightness of the LCD display (1: dark, 2: bright)."""
        if brightness not in [1, 2]:
            raise GPT9803ValidationError("Brightness must be 1 (dark) or 2 (bright).")
        self._write(f"SYSTem:LCD:BRIGhtness {brightness}")
        self.check_errors()

    def set_buzzer_sounds(self, pass_sound=None, fail_sound=None):
        """
        Enables or disables buzzer sound for PASS/FAIL judgments.
        :param pass_sound: True to enable, False to disable. None to skip.
        :param fail_sound: True to enable, False to disable. None to skip.
        """
        if pass_sound is not None:
            val = "ON" if pass_sound else "OFF"
            self._write(f"SYSTem:BUZZer:PSOUND {val}")
            self.check_errors()
        if fail_sound is not None:
            val = "ON" if fail_sound else "OFF"
            self._write(f"SYSTem:BUZZer:FSOUND {val}")
            self.check_errors()

    def set_buzzer_durations(self, pass_time=None, fail_time=None):
        """
        Sets buzzer duration (0.2 to 999.9 seconds).
        :param pass_time: Duration of PASS sound in seconds. None to skip.
        :param fail_time: Duration of FAIL sound in seconds. None to skip.
        """
        if pass_time is not None:
            if not (0.2 <= pass_time <= 999.9):
                raise GPT9803ValidationError("Buzzer PASS duration must be 0.2 - 999.9 seconds.")
            self._write(f"SYSTem:BUZZer:PTIMe {pass_time:.1f}")
            self.check_errors()
        if fail_time is not None:
            if not (0.2 <= fail_time <= 999.9):
                raise GPT9803ValidationError("Buzzer FAIL duration must be 0.2 - 999.9 seconds.")
            self._write(f"SYSTem:BUZZer:FTIMe {fail_time:.1f}")
            self.check_errors()

    # ==========================================
    # 2. FUNCTION COMMANDS
    # ==========================================

    def start_test(self):
        """Starts the currently selected test immediately."""
        logger.info("Starting test output...")
        self._write("FUNCtion:TEST ON")
        self.check_errors()

    def stop_test(self):
        """Stops/Aborts the running test immediately (turns off voltage)."""
        logger.info("Stopping test output (ABORT)...")
        self._write("FUNCtion:TEST OFF")
        self.check_errors()

    def get_test_status(self):
        """Queries if a test is currently running."""
        status = self.query("FUNCtion:TEST?")
        return status == "TEST ON"

    def set_main_function(self, mode):
        """Changes the mode between 'MANU' and 'AUTO'."""
        mode = mode.upper()
        if mode not in ["MANU", "AUTO"]:
            raise GPT9803ValidationError("Mode must be 'MANU' or 'AUTO'.")
        self._write(f"MAIN:FUNCtion {mode}")
        self.check_errors()

    def get_measurement(self, step=None):
        """
        Retrieves measurement results.
        :param step: Optional step integer (1 to 16) for AUTO tests. If None, queries current MANU test.
        :return: Parsed dict of results (mode, status, voltage, value, time).
        """
        if step is not None:
            if not (1 <= step <= 16):
                raise GPT9803ValidationError("AUTO step query index must be 1 to 16.")
            cmd = f"MEASure{step}?"
        else:
            cmd = "MEASure?"
            
        resp = self.query(cmd)
        parts = [p.strip() for p in resp.split(",")]
        
        if len(parts) < 5:
            return {"raw_response": resp}
            
        return {
            "mode": parts[0],
            "status": parts[1],
            "voltage": parts[2],
            "value": parts[3],
            "time": parts[4]
        }

    # ==========================================
    # 3. MANUAL TEST CONFIGURATION COMMANDS
    # ==========================================

    def select_memory_step(self, step_number):
        """Selects a manual test step (0 to 100)."""
        if not (0 <= step_number <= 100):
            raise GPT9803ValidationError("Manual memory step must be between 0 and 100.")
        self._write(f"MANU:STEP {step_number}")
        self.check_errors()

    def set_manual_name(self, name):
        """Sets a 10-character alphanumeric name for the selected step."""
        if not name.isalnum() and "_" not in name:
            raise GPT9803ValidationError("Name must contain only alphanumeric characters and underscore.")
        if len(name) > 10:
            raise GPT9803ValidationError("Name length must be 10 characters or less.")
        if not name[0].isalpha():
            raise GPT9803ValidationError("Name must start with a letter.")
        self._write(f"MANU:NAME {name}")
        self.check_errors()

    def load_initial_settings(self):
        """Loads default initial settings for the selected manual step."""
        self._write("MANU:INITial")
        self.check_errors()

    def set_test_mode(self, mode):
        """Sets test mode for the selected step: 'ACW', 'DCW', 'IR', 'GB'."""
        mode = mode.upper()
        if mode not in ["ACW", "DCW", "IR", "GB"]:
            raise GPT9803ValidationError("Test mode must be 'ACW', 'DCW', 'IR', or 'GB'.")
        if mode == "GB" and "9804" not in self.device_model and "9904" not in self.device_model:
            logger.warning("Device model %s may not support Ground Bond (GB) mode.", self.device_model)
        self._write(f"MANU:EDIT:MODE {mode}")
        self.check_errors()

    def set_ramp_time(self, seconds):
        """Sets ramp-up time in seconds (0.1 to 999.9)."""
        if not (0.1 <= seconds <= 999.9):
            raise GPT9803ValidationError("Ramp time must be between 0.1 and 999.9 seconds.")
        self._write(f"MANU:RTIMe {seconds:.1f}")
        self.check_errors()

    def set_voltage(self, mode, voltage_kv):
        """Sets the test voltage for ACW, DCW, or IR in kV."""
        mode = mode.upper()
        if mode not in ["ACW", "DCW", "IR"]:
            raise GPT9803ValidationError("Voltage mode must be 'ACW', 'DCW', or 'IR'.")
            
        if mode == "ACW" and not (0.050 <= voltage_kv <= 5.000):
            raise GPT9803ValidationError("ACW voltage must be between 0.050 and 5.000 kV")
        elif mode == "DCW" and not (0.050 <= voltage_kv <= 6.000):
            raise GPT9803ValidationError("DCW voltage must be between 0.050 and 6.000 kV")
        elif mode == "IR" and not (0.050 <= voltage_kv <= 1.000):
            raise GPT9803ValidationError("IR voltage must be between 0.050 and 1.000 kV")
            
        self._write(f"MANU:{mode}:VOLTage {voltage_kv:.3f}")
        self.check_errors()

    def set_test_time(self, mode, time_seconds):
        """Sets test duration in seconds (0.5 to 999.9). Use 0 or False to turn OFF timer."""
        mode = mode.upper()
        if mode not in ["ACW", "DCW", "IR", "GB"]:
            raise GPT9803ValidationError("Mode must be 'ACW', 'DCW', 'IR', or 'GB'.")
            
        if time_seconds in [0, False, "OFF"]:
            val = "OFF"
        else:
            if not (0.5 <= time_seconds <= 999.9):
                raise GPT9803ValidationError("Test time must be 0 (OFF) or between 0.5 and 999.9 seconds.")
            val = f"{time_seconds:.1f}"
            
        self._write(f"MANU:{mode}:TTIMe {val}")
        self.check_errors()

    def set_acw_limits(self, high_ma, low_ma=0.0):
        """Sets ACW current limits in mA."""
        if not (0.001 <= high_ma <= 40.00):
            raise GPT9803ValidationError("ACW high limit must be 0.001 - 40.00 mA.")
        if not (0.000 <= low_ma <= 39.99):
            raise GPT9803ValidationError("ACW low limit must be 0.000 - 39.99 mA.")
        self._write(f"MANU:ACW:CHISet {high_ma:.3f}")
        self.check_errors()
        self._write(f"MANU:ACW:CLOSet {low_ma:.3f}")
        self.check_errors()

    def set_acw_frequency(self, freq):
        """Sets ACW test frequency (50 or 60 Hz)."""
        if freq not in [50, 60]:
            raise GPT9803ValidationError("ACW frequency must be 50 or 60 Hz.")
        self._write(f"MANU:ACW:FREQuency {freq}")
        self.check_errors()

    def set_dcw_limits(self, high_ma, low_ma=0.0):
        """Sets DCW current limits in mA."""
        if not (0.001 <= high_ma <= 10.00):
            raise GPT9803ValidationError("DCW high limit must be 0.001 - 10.00 mA.")
        if not (0.000 <= low_ma <= 9.999):
            raise GPT9803ValidationError("DCW low limit must be 0.000 - 9.999 mA.")
        self._write(f"MANU:DCW:CHISet {high_ma:.3f}")
        self.check_errors()
        self._write(f"MANU:DCW:CLOSet {low_ma:.3f}")
        self.check_errors()

    def set_ir_limits(self, low_m_ohm, high_m_ohm=None):
        """Sets Insulation Resistance limits in MΩ. Set high_m_ohm=None for NULL."""
        if not (0.1 <= low_m_ohm <= 9500):
            raise GPT9803ValidationError("IR low limit must be 0.1 - 9500 MΩ.")
        self._write(f"MANU:IR:RLOSet {low_m_ohm:.1f}")
        self.check_errors()
        
        if high_m_ohm is None or high_m_ohm == "NULL":
            val = "NULL"
        else:
            if not (0.00 <= high_m_ohm <= 9500):
                raise GPT9803ValidationError("IR high limit must be NULL or between 0.00 and 9500 MΩ.")
            val = f"{high_m_ohm:.1f}"
        self._write(f"MANU:IR:RHISet {val}")
        self.check_errors()

    def set_gb_parameters(self, current_a, high_m_ohm, low_m_ohm=None):
        """Sets Ground Bond parameters (Amps and high/low mΩ resistance limits)."""
        if "9804" not in self.device_model and "9904" not in self.device_model:
            logger.warning("Device model %s may not support Ground Bond (GB) tests.", self.device_model)
            
        if not (3.00 <= current_a <= 32.00):
            raise GPT9803ValidationError("GB current must be between 3.00 and 32.00 A.")
        if not (0.0 <= high_m_ohm <= 650.0):
            raise GPT9803ValidationError("GB high limit must be 0.0 - 650.0 mΩ.")
            
        self._write(f"MANU:GB:CURRent {current_a:.2f}")
        self.check_errors()
        self._write(f"MANU:GB:RHISet {high_m_ohm:.1f}")
        self.check_errors()
        
        if low_m_ohm is not None:
            self._write(f"MANU:GB:RLOSet {low_m_ohm:.1f}")
            self.check_errors()

    # ==========================================
    # 4. UTILITIES AND SAFETY CONFIGURATIONS
    # ==========================================

    def set_utility_maxhold(self, enabled):
        """Enables or disables MAXHold utility (saves the highest reading)."""
        val = "ON" if enabled else "OFF"
        self._write(f"MANU:UTILity:MAXHold {val}")
        self.check_errors()

    def set_utility_failmode(self, enabled):
        """Enables or disables FAILmode (locks device on FAIL until STOP key is pressed)."""
        val = "ON" if enabled else "OFF"
        self._write(f"MANU:UTILity:FAILmode {val}")
        self.check_errors()

    # ==========================================
    # 5. AUTO SEQUENCE COMMANDS
    # ==========================================

    def select_auto_step(self, step):
        """Selects the main AUTO sequence memory page (1 to 100)."""
        if not (1 <= step <= 100):
            raise GPT9803ValidationError("AUTO step must be between 1 and 100.")
        self._write(f"AUTO:STEP {step}")
        self.check_errors()

    def set_auto_name(self, name):
        """Sets a name for the auto sequence (max 10 chars)."""
        if len(name) > 10:
            raise GPT9803ValidationError("AUTO name must be 10 characters or less.")
        self._write(f"AUTO:NAME {name}")
        self.check_errors()

    def add_auto_step(self, test_mode, manu_step):
        """Adds a manual test step to the current auto sequence."""
        test_mode = test_mode.upper()
        if test_mode not in ["ACW", "DCW", "IR", "GB"]:
            raise GPT9803ValidationError("Test mode must be 'ACW', 'DCW', 'IR', or 'GB'.")
        if not (1 <= manu_step <= 100):
            raise GPT9803ValidationError("Manual step must be 1 to 100.")
        self._write(f"AUTO:EDIT:ADD {test_mode},{manu_step}")
        self.check_errors()

    def delete_auto_step(self):
        """Deletes the current selected step inside the auto sequence page."""
        self._write("AUTO:PAGE:DEL")
        self.check_errors()

    def move_auto_step(self, from_idx, to_idx):
        """Moves an auto step position inside the sequence (1 to 16)."""
        if not (1 <= from_idx <= 16) or not (1 <= to_idx <= 16):
            raise GPT9803ValidationError("AUTO page indices must be between 1 and 16.")
        self._write(f"AUTO:PAGE:MOVE {from_idx},{to_idx}")
        self.check_errors()

    def swap_auto_step(self, idx1, idx2):
        """Swaps two auto step positions inside the sequence (1 to 16)."""
        if not (1 <= idx1 <= 16) or not (1 <= idx2 <= 16):
            raise GPT9803ValidationError("AUTO page indices must be between 1 and 16.")
        self._write(f"AUTO:PAGE:SWAP {idx1},{idx2}")
        self.check_errors()

    def set_auto_step_skip(self, enabled):
        """Sets whether the current step is skipped (ON) or executed (OFF) in the sequence."""
        val = "ON" if enabled else "OFF"
        self._write(f"AUTO:PAGE:SKIP {val}")
        self.check_errors()

    def set_test_ok_return(self, enabled):
        """Sets whether the test sequence continues after a FAIL (ON) or stops (OFF)."""
        val = "ON" if enabled else "OFF"
        self._write(f"TESTok:RETurn {val}")
        self.check_errors()

    # ==========================================
    # CONTEXT MANAGER & INFRASTRUCTURE
    # ==========================================

    def __enter__(self):
        """Context manager entry."""
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.disconnect()


# Quick Usage Example:
if __name__ == "__main__":
    port_name = "COM3"
    print(f"--- GW Instek Safety Tester Complete Driver Demo ({port_name}) ---")
    
    try:
        with GPT9803(port=port_name, baudrate=9600) as tester:
            # 1. Set general system configurations
            tester.set_lcd_contrast(5)
            tester.set_buzzer_sounds(pass_sound=True, fail_sound=True)
            tester.set_buzzer_durations(pass_time=1.5, fail_time=2.0)
            
            # 2. Select manual mode and set up ACW Test
            tester.set_main_function("MANU")
            tester.select_memory_step(1)
            tester.set_test_mode("ACW")
            tester.set_voltage("ACW", 1.500)      # 1.5 kV
            tester.set_test_time("ACW", 5.0)      # 5 seconds
            tester.set_acw_limits(high_ma=5.00, low_ma=0.01)
            tester.set_ramp_time(1.0)             # 1.0 second ramp
            
            # 3. Start test execution
            tester.start_test()
            
            # 4. Monitor test status
            while tester.get_test_status():
                meas = tester.get_measurement()
                print(f"Testing [{meas['mode']}] | Status: {meas['status']} | V: {meas['voltage']} | I: {meas['value']} | Time: {meas['time']}")
                time.sleep(1.0)
                
            # 5. Final Result
            res = tester.get_measurement()
            print("\n--- TEST COMPLETED ---")
            print(f"Outcome: {res['status']}")
            print(f"Final Voltage: {res['voltage']}")
            print(f"Final Reading: {res['value']}")
            print(f"Test Duration: {res['time']}")
            
    except GPT9803Error as ex:
        print(f"Device Communication/Validation Error: {ex}")
    except Exception as ex:
        print(f"General Program Error: {ex}")
