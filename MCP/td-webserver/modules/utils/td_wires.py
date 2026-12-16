"""Reading the wires into an operator from its connectors.

Shared by capture_network_layout (capture_service) and get_td_nodes
(api_service). Like ``utils.td_errors`` it imports nothing from ``td``: it takes
operators as arguments, so the unit tests drive it with plain stand-ins.
"""

from typing import Optional


def parent_path(op) -> Optional[str]:
	try:
		parent = op.parent()
		return parent.path if parent is not None else None
	except Exception:
		return None


def wire(src_connector, dst_op, dst_index: int, kind: str = "op") -> dict:
	src = src_connector.owner
	entry = {
		'from_path': src.path,
		'from_output': src_connector.index,
		'to_path': dst_op.path,
		'to_input': dst_index,
	}
	if kind != "op":
		entry['kind'] = kind
	if parent_path(src) != parent_path(dst_op):
		entry['cross_comp'] = True
	return entry


def wires_into(op) -> list:
	"""Every wire arriving at ``op``: its input connectors (left side) and, for a
	COMP, its COMP input connectors (top). Older builds without connectors fall
	back to ``op.inputs`` (output index unknown there: None)."""
	out = []
	connectors = getattr(op, 'inputConnectors', None)
	if connectors is None:
		for i, src in enumerate(getattr(op, 'inputs', None) or []):
			if src is None:
				continue
			entry = {'from_path': src.path, 'from_output': None,
					 'to_path': op.path, 'to_input': i}
			if parent_path(src) != parent_path(op):
				entry['cross_comp'] = True
			out.append(entry)
		return out
	for kind, conns in (("op", connectors), ("comp", getattr(op, 'inputCOMPConnectors', None) or [])):
		for conn in conns:
			for src_conn in getattr(conn, 'connections', None) or []:
				out.append(wire(src_conn, op, conn.index, kind))
	return out
