import React from "react";
import {
  AbsoluteFill,
  interpolate,
  Sequence,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { z } from "zod";
import { zColor } from "@remotion/zod-types";
import { loadFont } from "@remotion/google-fonts/Inter";

// Font load qua Google Fonts để render giống nhau trên Windows và trong Docker
const { fontFamily } = loadFont("normal", {
  weights: ["400", "800"],
  subsets: ["latin", "vietnamese"],
});

/**
 * Template video dựng từ danh sách "scene" (JSON).
 * Claude chỉ cần sinh props theo schema này là có video hoàn chỉnh,
 * không phải viết component mới cho các video dạng text/slide đơn giản.
 */
export const sceneSchema = z.object({
  title: z.string(),
  subtitle: z.string().optional(),
  background: zColor(),
  color: zColor(),
  durationInSeconds: z.number().min(0.5),
});

export const sceneVideoSchema = z.object({
  scenes: z.array(sceneSchema).min(1),
});

export type SceneVideoProps = z.infer<typeof sceneVideoSchema>;

export const getSceneVideoDuration = (props: SceneVideoProps, fps: number) =>
  props.scenes.reduce(
    (sum, s) => sum + Math.round(s.durationInSeconds * fps),
    0,
  );

const Scene: React.FC<z.infer<typeof sceneSchema>> = ({
  title,
  subtitle,
  background,
  color,
  durationInSeconds,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const total = Math.round(durationInSeconds * fps);

  const enter = spring({ frame, fps, config: { damping: 200 } });
  const exit = interpolate(frame, [total - 10, total], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const subEnter = spring({
    frame: frame - 8,
    fps,
    config: { damping: 200 },
  });

  return (
    <AbsoluteFill
      style={{
        background,
        color,
        justifyContent: "center",
        alignItems: "center",
        padding: 120,
        textAlign: "center",
        fontFamily,
        opacity: exit,
      }}
    >
      <div
        style={{
          fontSize: 110,
          fontWeight: 800,
          lineHeight: 1.1,
          transform: `translateY(${(1 - enter) * 60}px)`,
          opacity: enter,
        }}
      >
        {title}
      </div>
      {subtitle ? (
        <div
          style={{
            marginTop: 40,
            fontSize: 50,
            opacity: subEnter * 0.85,
            transform: `translateY(${(1 - subEnter) * 40}px)`,
          }}
        >
          {subtitle}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

export const SceneVideo: React.FC<SceneVideoProps> = ({ scenes }) => {
  const { fps } = useVideoConfig();
  let from = 0;
  return (
    <AbsoluteFill>
      {scenes.map((scene, i) => {
        const duration = Math.round(scene.durationInSeconds * fps);
        const start = from;
        from += duration;
        return (
          <Sequence
            key={i}
            from={start}
            durationInFrames={duration}
            name={scene.title}
          >
            <Scene {...scene} />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
