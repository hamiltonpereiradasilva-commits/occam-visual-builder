"""Commit a visual document and generated main source to an existing project."""
from pathlib import Path

from .codegen import generate
from .serialization import dumps, semantic_identity


def generate_project(project, doc, target):
    if not doc.path:
        raise ValueError('Save the visual document in the project first.')
    document = Path(doc.path).resolve()
    target = Path(target)
    relative = str(target.resolve().relative_to(project.root))
    visual_relative = str(document.relative_to(project.root))
    if (not document.name.endswith('.occvis.json') or target.suffix != '.occ'
            or any('.ovb' in Path(name).parts for name in (relative, visual_relative))):
        raise ValueError('Choose an .occvis.json document and an .occ source in the project.')
    if not doc.metadata.get('hostio'):
        raise ValueError('Enable the T425 HOSTIO entry profile for project generation.')
    source, mapping = generate(doc)
    entry = doc.root.props['entry']
    config = project.file(project.configuration)
    data = project.data()
    data.update(source=relative, entry_procedure=entry,
                visual_document={'path': visual_relative, 'semantic_sha256': semantic_identity(doc)})
    writes = {document: dumps(doc).encode('utf-8'), target: source.encode('utf-8'),
              config: project.configuration_for(relative, entry)}
    project._commit(data, writes)
    return mapping
