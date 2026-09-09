"""Small prompt fragments used by the optional Bob analysis modes."""

PROMPTS = {
    'architecture_mapping': (
        'Map the repository into major architectural components. '
        'For each component return its name, purpose, files and external-interface status.'
    ),
    'entry_points': (
        'Identify external-facing entry points such as HTTP handlers, CLI commands and webhooks. '
        'Include the file, handler, input types and authentication evidence when it is observable.'
    ),
    'data_flow': (
        'Trace plausible user-controlled input paths toward persistence or sensitive sinks. '
        'Separate observed validation from validation that could not be confirmed.'
    ),
    'privilege_boundary': (
        'Identify authentication and authorization boundaries. '
        'Report inconsistent enforcement or trust assumptions without presenting uncertain evidence as confirmed exploitation.'
    ),
    'risk_summary': (
        'Prioritize findings as critical, high, medium or low and produce concise remediation suggestions. '
        'Each suggestion should identify the reason, impacted files, effort and an optional code example.'
    ),
}
