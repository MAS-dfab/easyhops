from __future__ import annotations

import math
import re
from enum import Enum
from typing import TYPE_CHECKING
from typing import Optional

from compas.geometry import Frame
from compas.geometry import Vector
from compas.geometry import angle_vectors
from compas.tolerance import TOL

from .base_commands import WorkPlaneCommand
from .hop_core import EasySnapXY
from .hop_core import EasySnapZ
from .hop_core import hop_call_args

if TYPE_CHECKING:
    from compas_timber.fabrication import DoubleCut


_AXIS_TOL = 1e-6  # how far from horizontal or from its side a frame's axis may be, as a unit vector component


class WorkPlane(str, Enum):
    """Standard HOPS work plane type definitions.

    Parameters:
    ----------
    TOP : literal("EBENE0()")
        Standard top view (absolute coordinates)
    FRONT : literal("EBENE1()")
        Front view
    START : literal("EBENE2()")
        Start view
    BACK : literal("EBENE3()")
        Side view
    END : literal("EBENE4()")
        End view
    UNKNOWN : literal("UNKNOWN")
        Unknown or unrecognized work plane
    """

    TOP = "EBENE0()"
    FRONT = "EBENE1()"
    START = "EBENE2()"
    BACK = "EBENE3()"
    END = "EBENE4()"
    UNKNOWN = "UNKNOWN"

    def __str__(self):
        return self.value

    @classmethod
    def from_ref_sides(cls, ref_side_index: int, machine_ref_side_index: int) -> "Optional[WorkPlane]":
        """The plane a processing on ``ref_side_index`` is machined on, with ``machine_ref_side_index`` up.

        Parameters:
        ----------
        ref_side_index : int
            The processing's BTLx reference side (0-3 the long sides, 4 the start, 5 the end).
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).

        Returns:
        --------
        :class:`WorkPlane` or None
            None for the side facing the consoles, which no plane reaches.

        Example:
        --------
            >>> WorkPlane.from_ref_sides(1, 0)
            <WorkPlane.FRONT: 'EBENE1()'>
            >>> WorkPlane.from_ref_sides(2, 0) is None
            True
        """
        if machine_ref_side_index not in range(4):
            raise ValueError(f"machine_ref_side_index must be a long side (0-3), got {machine_ref_side_index}")
        if ref_side_index == 4:
            return cls.START
        if ref_side_index == 5:
            return cls.END
        return (cls.TOP, cls.FRONT, None, cls.BACK)[(ref_side_index - machine_ref_side_index) % 4]

    @classmethod
    def from_hop_line(cls, line: str) -> "WorkPlane":
        """Parse EBENE command from HOPS line.

        Parameters:
        ----------
        line : str
            HOPS EBENE(...) command line

        Returns:
        --------
        :class:`WorkPlane`
            Parsed WorkPlane enum member

        Example:
        --------
            >>> WorkPlane.from_hop_line("EBENE0()")
            <WorkPlane.TOP: 'EBENE0()'>
            >>> WorkPlane.from_hop_line("EBENE(1)")
            <WorkPlane.FRONT: 'EBENE1()'>
        """
        # Try to match EBENE0() format first
        if line.strip() in cls._value2member_map_:
            return cls(line.strip())

        # Try to match EBENE(n) format
        match = re.match(r"EBENE\((\d+)\)", line.strip())
        if match:
            plane_num = int(match.group(1))
            plane_map = {
                0: cls.TOP,
                1: cls.FRONT,
                2: cls.START,
                3: cls.BACK,
                4: cls.END,
            }
            if plane_num in plane_map:
                return plane_map[plane_num]

        raise ValueError(f"Invalid EBENE line: {line}")


class FreePlane(WorkPlaneCommand):
    """EBENEF (Free View) parametric work plane definition.

    Defines a free view coordinate system where all subsequent machining operations
    and coordinate values are related to this new coordinate system.

    The transformation sequence is:
        1. Tilt the view (rotation around X-axis)
        2. Rotate the view (rotation around Z-axis)
        3. Shift the view to the specified origin point
        4. Apply Z-offset in the direction of the defined view

    Parameters:
    ----------
    x : float
        X-coordinate of the free view zero point (origin)
    y : float
        Y-coordinate of the free view zero point (origin)
    z : float
        Z-coordinate of the free view zero point (origin)
    tilt_angle : float
        Tilt angle β2 in degrees (rotation around X-axis)
        Applied first in transformation sequence
    rotation_angle : float
        Rotation angle β1 in degrees (rotation around Z-axis)
        Applied after tilting the view
    easy_snap_xy : Optional[EasySnapXY]
        Corner snap mode for XY movement. See EasySnapXY enum for options. If None, defaults to EasySnapXY.DISABLED
    easy_snap_z : Optional[EasySnapZ]
        Corner snap mode for Z movement. See EasySnapZ enum for options. If None, defaults to EasySnapZ.RELATIVE
    offset_z : Optional[float]
        Z-axis offset for depth calculations. If None, defaults to 0.0

    Example:
    --------
        >>> plane = FreePlane(x=100, y=50, z=0, tilt_angle=0, rotation_angle=45)
        >>> str(plane)
        'EBENEF(100,50,0,45,0)'
        >>> plane.easy_snap_xy = 10
        >>> str(plane)
        'EBENEF(100,50,0,45,0,10)'
        'EBENEF(x=2058.631,y=-19.864,z=384.569,tilt=64.735,angle=180, snapXY=0,snapZ=0,offset_z=666)'
    """

    def __init__(
        self,
        x: float,
        y: float,
        z: float,
        tilt_angle: float,
        rotation_angle: float,
        easy_snap_xy: Optional[EasySnapXY] = EasySnapXY.DISABLED,
        easy_snap_z: Optional[EasySnapZ] = EasySnapZ.RELATIVE,
        offset_z: Optional[float] = 0.0,
    ):
        super().__init__()
        self._x = None
        self._y = None
        self._z = None
        self._tilt_angle = None
        self._rotation_angle = None
        self._easy_snap_xy = None
        self._easy_snap_z = None
        self._offset_z = None

        self.x = x
        self.y = y
        self.z = z
        self.tilt_angle = tilt_angle
        self.rotation_angle = rotation_angle
        self.easy_snap_xy = easy_snap_xy
        self.easy_snap_z = easy_snap_z
        self.offset_z = offset_z

    @property
    def x(self) -> float:
        """X-coordinate of the free view zero point."""
        return self._x

    @x.setter
    def x(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError(f"x must be a number, got {type(value).__name__}")
        self._x = float(value)

    @property
    def y(self) -> float:
        """Y-coordinate of the free view zero point."""
        return self._y

    @y.setter
    def y(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError(f"y must be a number, got {type(value).__name__}")
        self._y = float(value)

    @property
    def z(self) -> float:
        """Z-coordinate of the free view zero point."""
        return self._z

    @z.setter
    def z(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError(f"z must be a number, got {type(value).__name__}")
        self._z = float(value)

    @property
    def tilt_angle(self) -> float:
        """Tilt angle β2 in degrees (rotation around X-axis)."""
        return self._tilt_angle

    @tilt_angle.setter
    def tilt_angle(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError(f"tilt_angle must be a number, got {type(value).__name__}")
        if not (0 <= value <= 180):
            raise ValueError(f"tilt_angle must be between 0 and 180 degrees, got {value}")
        self._tilt_angle = float(value)

    @property
    def rotation_angle(self) -> float:
        """Rotation angle β1 in degrees (rotation around Z-axis)."""
        return self._rotation_angle

    @rotation_angle.setter
    def rotation_angle(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError(f"rotation_angle must be a number, got {type(value).__name__}")
        self._rotation_angle = float(value)

    @property
    def easy_snap_xy(self) -> int:
        """Corner snap mode for XY movement (0-9)."""
        return self._easy_snap_xy

    @easy_snap_xy.setter
    def easy_snap_xy(self, value):
        if isinstance(value, EasySnapXY):
            value = value.value
        elif not isinstance(value, int):
            raise TypeError(f"easy_snap_xy must be EasySnapXY enum or int, got {type(value).__name__}")

        if not 0 <= value <= 9:
            raise ValueError(f"easy_snap_xy must be between 0 and 9, got {value}")
        self._easy_snap_xy = value

    @property
    def easy_snap_z(self) -> int:
        """Corner snap mode for Z movement (0-2)."""
        return self._easy_snap_z

    @easy_snap_z.setter
    def easy_snap_z(self, value):
        if isinstance(value, EasySnapZ):
            value = value.value
        elif not isinstance(value, int):
            raise TypeError(f"easy_snap_z must be EasySnapZ enum or int, got {type(value).__name__}")
        if not 0 <= value <= 2:
            raise ValueError(f"easy_snap_z must be between 0 and 2, got {value}")
        self._easy_snap_z = value

    @property
    def offset_z(self) -> float:
        """Z-axis offset for depth calculations."""
        return self._offset_z

    @offset_z.setter
    def offset_z(self, value):
        if not isinstance(value, (int, float)):
            raise TypeError(f"offset_z must be a number, got {type(value).__name__}")
        self._offset_z = float(value)

    @staticmethod
    def _format_number(value: float) -> str:
        """Format number intelligently - integers without decimals, floats with 3 decimals.

        Parameters
        ----------
        value : float
            The number to format.

        Returns
        -------
        str
            Formatted number string.
        """
        if isinstance(value, int) or value == int(value):
            return str(int(value))
        return f"{value:.3f}"

    def _to_hop_line(self) -> str:
        """Return EBENEF command string.

        Returns:
            Formatted EBENEF command with minimal required parameters
        """
        params = [
            self._format_number(self.x),
            self._format_number(self.y),
            self._format_number(self.z),
            self._format_number(self.tilt_angle),
            self._format_number(self.rotation_angle),
            str(self.easy_snap_xy),
            str(self.easy_snap_z),
            self._format_number(self.offset_z),
        ]
        return f"EBENEF({','.join(params)})"

    def __repr__(self) -> str:
        """Return detailed string representation for debugging."""
        return f"FreePlane(x={self.x}, y={self.y}, z={self.z}, tilt={self.tilt_angle}°, rotation={self.rotation_angle}°, easy_snap_xy={self.easy_snap_xy}, easy_snap_z={self.easy_snap_z}, offset_z={self.offset_z})"  # noqa: E501

    @classmethod
    def from_frame(cls, frame: Frame, easy_snap_xy=EasySnapXY.DISABLED, easy_snap_z=EasySnapZ.RELATIVE, offset_z=0.0) -> "FreePlane":
        """Create FreePlane from a COMPAS Frame.

        EBENEF turns the part's frame about its X axis by the tilt, then about Z by the rotation, so the
        plane's x axis is ``(cos rotation, sin rotation, 0)`` and its normal
        ``(sin rotation sin tilt, -cos rotation sin tilt, cos tilt)``. This is the inverse: the frame's x axis
        must be horizontal, and its normal must lean to the right of it (a tilt in HOPS's 0 to 180 degrees).

        Parameters:
        ----------
        frame : :class:`~compas.geometry.Frame`
            Frame defining origin and orientation of the work plane, in the part's coordinates.
        easy_snap_xy : :class:`EasySnapXY`, optional
            XY snap mode. Defaults to ``EasySnapXY.DISABLED``.
        easy_snap_z : :class:`EasySnapZ`, optional
            Z snap mode. Defaults to ``EasySnapZ.RELATIVE``.
        offset_z : float, optional
            Z-axis offset. Defaults to 0.0.

        Returns:
        --------
        :class:`FreePlane`
            The free plane whose axes are the frame's.

        Raises:
        -------
        ValueError
            If no EBENEF has the frame's axes.
        """
        if not isinstance(frame, Frame):
            raise TypeError(f"Input must be a compas.geometry.Frame instance, got {type(frame).__name__}")

        xaxis, zaxis = frame.xaxis, frame.zaxis
        if not TOL.is_zero(xaxis.z, tol=_AXIS_TOL):
            raise ValueError(f"EBENEF keeps its x axis horizontal; this frame's x axis rises {math.degrees(math.asin(xaxis.z)):.3f} degrees.")
        rotation_angle = math.degrees(math.atan2(xaxis.y, xaxis.x))
        # the normal leans towards (sin rotation, -cos rotation, 0), the x axis turned -90 degrees
        if TOL.is_negative(xaxis.y * zaxis.x - xaxis.x * zaxis.y, tol=_AXIS_TOL):
            raise ValueError("EBENEF tilts between 0 and 180 degrees only; this frame needs a negative tilt: turn its x axis around.")
        tilt_angle = math.degrees(angle_vectors(Vector(0, 0, 1), zaxis))

        return cls(
            x=frame.point.x,
            y=frame.point.y,
            z=frame.point.z,
            rotation_angle=(rotation_angle + 180) % 360 - 180,
            tilt_angle=tilt_angle,
            easy_snap_xy=easy_snap_xy,
            easy_snap_z=easy_snap_z,
            offset_z=offset_z,
        )

    @classmethod
    def from_hop_line(cls, line: str) -> "FreePlane":
        """Parse EBENEF command from HOPS line.

        Parameters:
        ----------
        line : str
            HOPS EBENEF(...) command line

        Returns:
        --------
        :class:`FreePlane`
            Parsed FreePlane instance

        Example:
        --------
            >>> FreePlane.from_hop_line("EBENEF(1351.763,268.987,182.642,13.003,0,0,0,0)")
            FreePlane(x=1351.763, y=268.987, z=182.642, tilt=13.003°, rotation=0.0°, ...)
        """
        # 5, 7 or 8 parameters: x, y, z, tilt, rotation[, snap_xy, snap_z[, offset_z]]
        # (the order HOPS writes, e.g. its macros' EBENEF(XPOS,YPOS,0,90,rotation))
        for count in (8, 7, 5):
            a = hop_call_args(line, "EBENEF", count)
            if a is not None:
                return cls(
                    x=float(a[0]),
                    y=float(a[1]),
                    z=float(a[2]),
                    tilt_angle=float(a[3]),
                    rotation_angle=float(a[4]),
                    easy_snap_xy=EasySnapXY(int(float(a[5]))) if count > 5 else EasySnapXY.DISABLED,
                    easy_snap_z=EasySnapZ(int(float(a[6]))) if count > 5 else EasySnapZ.RELATIVE,
                    offset_z=float(a[7]) if count > 7 else 0.0,
                )

        raise ValueError(f"Invalid EBENEF line: {line}")
