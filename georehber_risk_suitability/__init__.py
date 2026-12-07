def classFactory(iface):
    from .plugin import RiskSuitabilityPlugin
    return RiskSuitabilityPlugin(iface)
