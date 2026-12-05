import type { ChatMessage } from "../pages/Chat/hooks/useChat";
import type { AssistantTurnSplit } from "../pages/Chat/utils/messageContent";
import {
  collectToolMediaFromToolData,
  toolDeliversMedia,
  type ToolMediaItem,
  type ToolFileItem,
} from "./toolMediaBlocks";

export type TurnToolMedia = {
  images: ToolMediaItem[];
  videos: ToolMediaItem[];
  files: ToolFileItem[];
};

/**
 * Media the tools of one turn produced, for the reply area.
 *
 * Octop shows only allow-listed delivery tools there (the rest stay in their tool
 * cards). ``anyTool`` is for the Bot client, which hides tool cards: media blocks any
 * tool returned (browser screenshots, MCP images, images read back) land in the reply.
 * Image paths guessed from plain text still come only from delivery tools.
 */
export function collectTurnToolMedia(
  split: AssistantTurnSplit,
  agentId?: string | null,
  options: { anyTool?: boolean } = {},
): TurnToolMedia {
  const images: ToolMediaItem[] = [];
  const videos: ToolMediaItem[] = [];
  const files: ToolFileItem[] = [];
  const anyTool = options.anyTool === true;

  for (const msg of split?.tools ?? []) {
    const owner = msg.speakerAgentId?.trim() || agentId;
    const delivers = anyTool || toolDeliversMedia(msg.toolData);
    if (!delivers && (!msg.attachments || msg.attachments.length === 0)) {
      continue;
    }
    const batch = collectToolMediaFromToolData(
      delivers ? msg.toolData : undefined,
      owner,
      msg.attachments,
    );
    images.push(...batch.images);
    videos.push(...batch.videos);
    files.push(...batch.files);
  }

  return { images, videos, files };
}

export function collectMessageToolMedia(
  message: ChatMessage,
  agentId?: string | null,
): TurnToolMedia {
  return collectToolMediaFromToolData(
    message.toolData,
    agentId,
    message.attachments,
  );
}
