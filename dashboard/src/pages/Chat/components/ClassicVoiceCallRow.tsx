import cx from "classnames";
import VoiceCallCard from "../../../components/VoiceCall/VoiceCallCard";
import type { VoiceCallCardData } from "../../../utils/voiceCall/card";
import { SpeakerAvatar } from "./GeneratingIndicator";
import styles from "../index.module.less";

/** A finished call in the classic chat: the expert's avatar beside the card, like any reply. */
export default function ClassicVoiceCallRow({
  data,
  botName,
}: {
  data: VoiceCallCardData;
  botName?: string;
}) {
  return (
    <div className={cx(styles.messageBubble, styles.assistantBubble)}>
      <SpeakerAvatar working={false} />
      <div className={styles.bubbleContent}>
        <VoiceCallCard data={data} botName={botName} showVoice={false} />
      </div>
    </div>
  );
}
