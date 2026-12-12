"""ChimeraX bundle entry point for Residue Painter.

ChimeraX imports this module to find ``bundle_api``, which tells it how to start the
tool and how to find the tool's class again when a session is restored.
"""

from chimerax.core.toolshed import BundleAPI

TOOL_NAME = "Residue Painter"


class _ResiduePainterAPI(BundleAPI):
    """The bundle's interface to ChimeraX's toolshed."""

    api_version = 1

    @staticmethod
    def start_tool(session, bi, ti):
        """Start the tool when the user opens it from the Tools menu.

        Args:
            session: The ChimeraX session.
            bi: The bundle's BundleInfo (unused).
            ti: The ToolInfo for the tool being started.

        Returns:
            The new ResiduePainterTool.

        Raises:
            ValueError: If ``ti`` names a tool this bundle doesn't provide.
        """
        if ti.name == TOOL_NAME:
            from .tool import ResiduePainterTool
            return ResiduePainterTool(session, ti.name)
        raise ValueError(f"trying to start unknown tool: {ti.name}")

    @staticmethod
    def get_class(class_name):
        """Return a class saved in a session, so ChimeraX can restore it.

        Args:
            class_name: The class name recorded in the session file.

        Returns:
            The class with that name.

        Raises:
            ValueError: If this bundle has no class with that name.
        """
        if class_name == "ResiduePainterTool":
            from .tool import ResiduePainterTool
            return ResiduePainterTool
        raise ValueError(f"unknown class name: {class_name}")


bundle_api = _ResiduePainterAPI()
