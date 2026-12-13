"""What the camera has seen of the floor plan, and from how many directions.

A map needs every surface photographed from several angles to triangulate it. Where
the phone stood says nothing about that; how many sides a spot was looked at from does.
Each snapshot's horizontal field of view is swept over a grid, and every cell inside it
remembers the direction of the ray that saw it, in eight 45° sectors.

Nothing stops a ray here, so the reach stands in for walls. At the faculty the walls of
the model will clip it.
"""
import math

import numpy as np

COLORS = {1: (220, 50, 47), 2: (230, 180, 30), 3: (60, 170, 80)}  # sectors seen -> RGB
EMPTY = (40, 40, 40)


class Coverage:
    # 21°: the phone is held upright, so across the room it sees the sensor's short side,
    # 2·atan(540 / 1384) = 43° on the Redmi Note 10 Pro at 1920×1080.
    def __init__(self, cell_m=0.5, sectors=8, reach_m=4.0, half_fov_deg=21.0):
        self.cell = cell_m
        self.sectors = sectors
        self.reach = reach_m
        self.half_fov = math.radians(half_fov_deg)
        self.masks = {}  # (ix, iz) -> bitmask of the sectors the cell was seen from

    def _key(self, x, z):
        return (math.floor(x / self.cell), math.floor(z / self.cell))

    def add_view(self, x, z, forward_x, forward_z):
        """One snapshot at (x, z) looking along (forward_x, forward_z) on the floor."""
        heading = math.atan2(forward_x, forward_z)
        n = math.ceil(self.reach / self.cell)
        cx, cz = self._key(x, z)
        for ix in range(cx - n, cx + n + 1):
            for iz in range(cz - n, cz + n + 1):
                dx = (ix + 0.5) * self.cell - x
                dz = (iz + 0.5) * self.cell - z
                distance = math.hypot(dx, dz)
                if distance > self.reach or distance < 1e-9:
                    continue
                bearing = math.atan2(dx, dz)
                off = (bearing - heading + math.pi) % (2 * math.pi) - math.pi
                if abs(off) > self.half_fov:
                    continue
                sector = int((bearing % (2 * math.pi)) / (2 * math.pi) * self.sectors) % self.sectors
                self.masks[(ix, iz)] = self.masks.get((ix, iz), 0) | (1 << sector)

    def seen(self, x, z):
        """How many different sectors the cell holding (x, z) was seen from."""
        return bin(self.masks.get(self._key(x, z), 0)).count("1")

    def cells(self):
        """(ix, iz, sectors seen) for every cell seen at least once."""
        return [(ix, iz, bin(mask).count("1")) for (ix, iz), mask in self.masks.items()]

    def stats(self):
        """(cells seen, from 1 direction, from 2, from 3 or more)."""
        counts = [min(n, 3) for *_, n in self.cells()]
        return len(counts), counts.count(1), counts.count(2), counts.count(3)

    def image(self):
        """RGB picture of the grid with +z up, and the world (x, z) of its top-left corner."""
        if not self.masks:
            return np.zeros((1, 1, 3), np.uint8), (0.0, 0.0)
        xs = [k[0] for k in self.masks]
        zs = [k[1] for k in self.masks]
        x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
        image = np.empty((z1 - z0 + 1, x1 - x0 + 1, 3), np.uint8)
        image[:] = EMPTY
        for (ix, iz), mask in self.masks.items():
            image[z1 - iz, ix - x0] = COLORS[min(bin(mask).count("1"), 3)]
        return image, (x0 * self.cell, (z1 + 1) * self.cell)

    def pixel(self, x, z, corner):
        """(column, row) of a world point in the image that came with this corner."""
        return ((x - corner[0]) / self.cell, (corner[1] - z) / self.cell)
