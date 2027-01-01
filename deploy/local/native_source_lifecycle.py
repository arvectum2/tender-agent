"""Portable native lifecycle predicates; no I/O or deployment authority.

Recovered from the accepted historical native schema133 coordinator,
SHA256 d842c37e9165b109774f72bd9e19651f9604399c6d96c6e0cf20d4a36eb7b87f.
The input registrations must already be obtained through the existing owned
service lifecycle and checked against independently admitted preimages.
This module cannot acquire a registration, start a process or issue a receipt.
"""


def owned_start_matches(initial, current, ready_pid):
    """Match an owned start to a real readiness process, never infer ownership."""
    return (
        current is not None
        and current['pid'] == ready_pid
        and type(ready_pid) is int
        and ready_pid > 1
        and all(current[k] == initial[k] for k in current if k not in ('pid', 'runs'))
        and (
            (initial['pid'] == current['pid'] and initial['runs'] == current['runs'])
            or (
                initial['pid'] is None
                and current['runs'] in (initial['runs'], initial['runs'] + 1)
            )
        )
    )
