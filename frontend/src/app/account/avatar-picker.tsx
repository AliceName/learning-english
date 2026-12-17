import Image from "next/image";
import ProfileAvatar from "@/components/profile-avatar";
import { avatarCharacters, avatarColors, avatarParts, mascotAvatar, withAvatarColor } from "@/lib/profile-avatar";
import styles from "./profile.module.css";

type PickerProps = {
  value: string | null;
  saved: string | null;
  editing: boolean;
  onChange: (value: string | null) => void;
};

export default function AvatarPicker({ value, saved, editing, onChange }: PickerProps) {
  const { color, palette, src } = avatarParts(value);
  const original = avatarParts(saved);
  const legacy = original.src && !original.character ? original.src : null;

  return <div className={styles.avatarPicker} id="profile-avatar" tabIndex={-1}>
    <fieldset className={styles.colors}>
      <legend>Màu nền</legend>
      <div>
        {avatarColors.map(item => <label key={item.value} title={item.label}>
          <input type="radio" name="avatar-color" value={item.value} aria-label={item.label}
            checked={color === item.value} onChange={() => onChange(withAvatarColor(value, item.value))} />
          <span style={{ backgroundColor: item.hex }} />
        </label>)}
      </div>
    </fieldset>
    <span className={styles.colorName}>{palette.label}</span>
    {editing && <fieldset className={styles.characters}>
      <legend className={styles.srOnly}>Ảnh đại diện</legend>
      <div>
        <label>
          <input type="radio" name="avatar-character" aria-label="Chữ cái" checked={!src} onChange={() => onChange(withAvatarColor(null, color))} />
          <span><b aria-hidden="true">Aa</b><small>Chữ cái</small></span>
        </label>
        {legacy && <label>
          <input type="radio" name="avatar-character" checked={src === legacy} onChange={() => onChange(withAvatarColor(legacy, color))} />
          <span><ProfileAvatar value={withAvatarColor(legacy, color)} name="" size={40} /><small>Gốc</small></span>
        </label>}
        {avatarCharacters.map(item => {
          const url = mascotAvatar(item.value, color);
          return <label key={item.value}>
            <input type="radio" name="avatar-character" checked={value === url} onChange={() => onChange(url)} />
            <span><Image src={url} alt="" width={40} height={40} unoptimized /><small>{item.label}</small></span>
          </label>;
        })}
      </div>
    </fieldset>}
  </div>;
}
