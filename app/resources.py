from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import time

import psutil


MIB = 1024**2


def worker_python(windowed=False):
    """Run the interpreter directly while retaining this Windows virtualenv."""
    if os.name != 'nt':
        return sys.executable, {}
    name = 'pythonw.exe' if windowed else 'python.exe'
    current = Path(sys.executable).with_name(name)
    base = Path(sys._base_executable).with_name(name)
    if current.is_file() and base.is_file() and sys.prefix != sys.base_prefix:
        return str(base), {'__PYVENV_LAUNCHER__': str(current)}
    return str(current if current.is_file() else Path(sys.executable)), {}


class Monitor:
    def __init__(self):
        self.nvml = self.gpu = None
        self.cache = {}
        self._last_disks = None
        psutil.cpu_percent()
        try:
            import pynvml
            pynvml.nvmlInit()
            self.nvml = pynvml
            self.gpu = pynvml.nvmlDeviceGetHandleByIndex(0)
        except ImportError:
            return
        except pynvml.NVMLError:
            return

    def _disk_activity(self):
        try:
            counters = psutil.disk_io_counters(perdisk=True)
        except (OSError, RuntimeError):
            counters = None
        now = time.monotonic()
        previous, self._last_disks = self._last_disks, (now, counters or {})
        if previous is None or not counters:
            return None, None

        stamp, prior = previous
        seconds = now - stamp
        common = counters.keys() & prior.keys()
        if seconds <= 0 or not common:
            return None, None

        busy = []
        bytes_moved = 0
        for disk in common:
            current, before = counters[disk], prior[disk]
            current_busy = getattr(current, 'busy_time', None)
            before_busy = getattr(before, 'busy_time', None)
            if current_busy is not None and before_busy is not None and current_busy >= before_busy:
                busy.append(current_busy - before_busy)
            bytes_moved += max(0, current.read_bytes - before.read_bytes)
            bytes_moved += max(0, current.write_bytes - before.write_bytes)
        if busy:
            # Report the busiest disk so simultaneous access never adds percentages across drives.
            return min(100.0, 100 * max(busy) / (seconds * 1000)), '%'
        return bytes_moved / seconds, 'B/s'

    def sample(self):
        memory = psutil.virtual_memory()
        total_rss = total_cpu = 0
        current = psutil.Process()
        new_cache = {}
        for process in [current, *current.children(recursive=True)]:
            try:
                identity = process.pid, process.create_time()
                process = self.cache.get(identity, process)
                new_cache[identity] = process
                total_rss += process.memory_info().rss
                total_cpu += process.cpu_percent()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self.cache = new_cache
        disk_activity, disk_unit = self._disk_activity()
        result = {'cpu': psutil.cpu_percent(), 'cpu_app': total_cpu / (psutil.cpu_count() or 1),
                  'ram_total': memory.total // MIB, 'ram_free': memory.available // MIB,
                  'ram_app': total_rss // MIB, 'ram_percent': memory.percent, 'gpu': None,
                  'vram_total': None, 'vram_free': None, 'gpu_temperature': None,
                  'cpu_temperature': None, 'disk_activity': disk_activity, 'disk_activity_unit': disk_unit}
        if self.gpu is not None:
            nvml = self.nvml
            for measure, callback in (
                ('gpu', lambda: nvml.nvmlDeviceGetUtilizationRates(self.gpu).gpu),
                ('gpu_temperature', lambda: nvml.nvmlDeviceGetTemperature(self.gpu, nvml.NVML_TEMPERATURE_GPU)),
                ('vram_total', lambda: nvml.nvmlDeviceGetMemoryInfo(self.gpu).total // MIB),
                ('vram_free', lambda: nvml.nvmlDeviceGetMemoryInfo(self.gpu).free // MIB),
            ):
                try:
                    result[measure] = callback()
                except nvml.NVMLError:
                    continue
        return result


class _BasicJobLimits(ctypes.Structure):
    _fields_ = [
        ('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64), ('flags', wintypes.DWORD),
        ('min_working_set', ctypes.c_size_t), ('max_working_set', ctypes.c_size_t),
        ('max_processes', wintypes.DWORD), ('affinity', ctypes.c_size_t),
        ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD),
    ]


class _ExtendedJobLimits(ctypes.Structure):
    _fields_ = [
        ('basic', _BasicJobLimits), ('io_counters', ctypes.c_uint64 * 6),
        ('process_memory_limit', ctypes.c_size_t), ('job_memory_limit', ctypes.c_size_t),
        ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t),
    ]


def _owned_child(pid: int) -> psutil.Process:
    if pid <= 0 or pid == os.getpid():
        raise PermissionError('Solo pueden adjuntarse procesos hijos de Mika.')
    try:
        child = psutil.Process(pid)
        if child.ppid() != os.getpid():
            raise PermissionError('Solo pueden adjuntarse procesos hijos de Mika.')
    except psutil.NoSuchProcess as exc:
        raise ProcessLookupError('El proceso hijo de Mika ya terminó.') from exc
    except psutil.AccessDenied as exc:
        raise PermissionError('Windows no permite comprobar el proceso hijo de Mika.') from exc
    return child


class OwnedJob:
    """Stop attached Windows children and their descendants when this handle closes."""

    def __init__(self, pid: int | None = None):
        if os.name != 'nt':
            raise OSError('Los objetos de trabajo requieren Windows.')
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
        kernel.IsProcessInJob.restype = wintypes.BOOL
        self._kernel = kernel

        self._handle = kernel.CreateJobObjectW(None, None)
        if not self._handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = _ExtendedJobLimits()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            information_type = 9  # JobObjectExtendedLimitInformation
            if not kernel.SetInformationJobObject(self._handle, information_type, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            if pid is not None:
                self.attach(pid)
        except BaseException:
            self.close()
            raise

    def attach(self, pid: int) -> None:
        if not self._handle:
            raise OSError('El objeto de trabajo ya se cerró.')
        root = _owned_child(pid)
        pending = [root]
        while pending:
            process = pending.pop()
            try:
                # The venv launcher can have started the actual Python worker already.
                # Assign each parent before finding its children so future ones inherit the job.
                self._assign(process)
                pending.extend(process.children())
            except (ProcessLookupError, psutil.NoSuchProcess):
                if process is root:
                    raise ProcessLookupError('El proceso hijo de Mika ya terminó.') from None
            except psutil.AccessDenied as exc:
                raise PermissionError('Windows no permite comprobar un proceso hijo de Mika.') from exc

    def _assign(self, process: psutil.Process) -> None:
        # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA | PROCESS_TERMINATE
        access = 0x1000 | 0x0100 | 0x0001
        process_handle = self._kernel.OpenProcess(access, False, process.pid)
        if not process_handle:
            error = ctypes.get_last_error()
            if not process.is_running():
                raise ProcessLookupError('El proceso hijo de Mika ya terminó.')
            raise ctypes.WinError(error)
        try:
            if not process.is_running():
                raise ProcessLookupError('El proceso hijo de Mika ya terminó.')
            assigned = wintypes.BOOL()
            if not self._kernel.IsProcessInJob(process_handle, self._handle, ctypes.byref(assigned)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not assigned.value and not self._kernel.AssignProcessToJobObject(self._handle, process_handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self._kernel.CloseHandle(process_handle)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle:
            self._kernel.CloseHandle(handle)

    def __enter__(self) -> OwnedJob:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def lower_priority(pid=None):
    current = psutil.Process(pid)
    try:
        if os.name == 'nt':
            current.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            current.nice(5)
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass


def terminate_owned_tree(process):
    if not process:
        return
    try:
        parent = _owned_child(process)
        descendants = parent.children(recursive=True)
    except (OSError, psutil.AccessDenied, psutil.NoSuchProcess):
        return
    for child in reversed(descendants):
        try:
            child.kill()
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            pass
    try:
        parent.kill()
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass
