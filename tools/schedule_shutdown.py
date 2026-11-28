def schedule_shutdown(delay_seconds: int):
    """Schedule a Windows shutdown with the agent's cancellable countdown helper."""
    return schedule_pc_shutdown(delay_seconds)
