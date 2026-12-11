"""Resource pause recognition and hysteresis for the desktop queue."""

from dataclasses import dataclass
import re

from .store import PROFILES


_REQUIRED_RAM = re.compile(r'(?:se necesitan|el modelo requiere|margen estimado de|traducción ligera)\s+(\d+)\s+mib')
_AUTOMATIC_PAUSE = ('pausa automática para liberar recursos', 'pausa automática por presión de recursos')


@dataclass(frozen=True)
class ResourceLimits:
    ram: int
    vram: int
    temperature_required: bool

    def safe(self, sample):
        temperature = sample.get('gpu_temperature')
        vram = sample.get('vram_free')
        return (sample['ram_free'] >= self.ram and (not self.vram or vram is not None and vram >= self.vram)
                and (temperature <= 80 if temperature is not None else not self.temperature_required))


def limits_for_pause(message, options, retries=0):
    """Return a safe launch margin only for a recognised, measurable resource pause."""
    message = message.casefold()
    explicit = _REQUIRED_RAM.search(message) if 'ram' in message else None
    if explicit is None and not message.startswith(_AUTOMATIC_PAUSE):
        return None
    profile = PROFILES.get(options.get('mode'), PROFILES['quality'])
    selected_floor = options.get('memory_floor_mib') or profile['memory_floor_mib']
    if options.get('backend') == 'marian':
        selected_floor = max(2100, options.get('light_memory_floor_mib') or 2200)
    floor = int(explicit[1]) if explicit else selected_floor
    reconstruction = 'pendiente por ram disponible' in message
    wants_gpu = options.get('gpu_layers') != 0 and options.get('backend') == 'vulkan'
    needs_vram = not reconstruction and (wants_gpu or 'mib de vram' in message)
    vram = (options.get('vram_floor_mib') or profile['vram_floor_mib']) + 384 if needs_vram else 0
    return ResourceLimits(floor + 384 + min(retries * 192, 1024), vram, '°c' in message)


@dataclass
class ResourceWait:
    project: str
    page: int
    limits: ResourceLimits
    earliest: float
    safe_since: float | None = None
    samples: int = 0

    def ready(self, sample, now):
        if now < self.earliest or not self.limits.safe(sample):
            self.safe_since = None
            self.samples = 0
            return False
        if self.safe_since is None:
            self.safe_since = now
        self.samples += 1
        return self.samples >= 3 and now - self.safe_since >= 10
