// Photos dropped on a view that does not take them (the history, spending,
// settings...) would make the browser open the file and leave the app. Here one
// photo goes to the reading page, several to the batch. The reading page and the
// batch take drops themselves.
import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { useBatch } from "../context/Batch";
import { useToast } from "../context/Toasts";
import { handOver } from "../lib/handover";
import { maybeHeif } from "../lib/heic";
import { useT } from "../lib/i18n";

const OWN_DROP = ["/", "/lote"];

export function DropAnywhere() {
  const navigate = useNavigate();
  const { add } = useBatch();
  const toast = useToast();
  const t = useT();
  const latest = useRef({ navigate, add, toast, t });
  latest.current = { navigate, add, toast, t };

  useEffect(() => {
    const carriesFiles = (event: DragEvent) => Boolean(event.dataTransfer?.types.includes("Files"));
    const over = (event: DragEvent) => { if (carriesFiles(event)) event.preventDefault(); };
    const drop = (event: DragEvent) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      if (OWN_DROP.includes(window.location.pathname)) return;
      const { navigate: go, add: queue, toast: say, t: tr } = latest.current;
      const images = [...(event.dataTransfer?.files ?? [])].filter((file) => file.type.startsWith("image/") || maybeHeif(file));
      if (!images.length) { say(tr("Usa uma foto JPG, PNG ou WebP."), "error"); return; }
      if (images.length === 1) {
        handOver(images[0]);
        go("/");
      } else {
        queue(images);
        go("/lote");
      }
    };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
    };
  }, []);

  return null;
}
