import { NiiVueViewer } from "./NiiVueViewer";

interface NiiVuePreviewProps {
  rawArtifactId: string;
}

export function NiiVuePreview({ rawArtifactId }: NiiVuePreviewProps) {
  return (
    <NiiVueViewer
      baseVolumeArtifactId={rawArtifactId}
      maskArtifactId={null}
      meshArtifactId={null}
    />
  );
}
