import "./index.css";
import { Composition, Folder } from "remotion";
import { HelloWorld } from "./HelloWorld";
import { Logo } from "./HelloWorld/Logo";
import { Title } from "./HelloWorld/Title";
import {
  getSceneVideoDuration,
  SceneVideo,
  sceneVideoSchema,
} from "./templates/SceneVideo";
import { CAM_VA_TI_DURATION, CamVaTi } from "./videos/cam-va-ti";

// Each <Composition> is an entry in the sidebar!

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Folder name="Elements">
        <Composition
          id="Logo"
          component={Logo}
          durationInFrames={150}
          fps={30}
          width={1920}
          height={1080}
          defaultProps={{
            logoColor1: "#91EAE4",
            logoColor2: "#86A8E7",
          }}
        />
        <Composition
          id="Title"
          component={Title}
          durationInFrames={115}
          fps={30}
          width={1920}
          height={1080}
          defaultProps={{
            titleText: "Welcome to Remotion",
            titleColor: "#000000",
          }}
        />
      </Folder>
      <Composition
        // You can take the "id" to render a video:
        // bunx remotion render HelloWorld
        id="HelloWorld"
        component={HelloWorld}
        durationInFrames={150}
        fps={30}
        width={1920}
        height={1080}
        // You can override these props for each render:
        // https://www.remotion.dev/docs/parametrized-rendering
        defaultProps={{
          titleText: "Welcome to Remotion",
          titleColor: "#000000",
        }}
      />

      <Folder name="Templates">
        <Composition
          id="SceneVideo"
          component={SceneVideo}
          schema={sceneVideoSchema}
          fps={30}
          width={1920}
          height={1080}
          durationInFrames={1}
          calculateMetadata={({ props }) => ({
            durationInFrames: getSceneVideoDuration(props, 30),
          })}
          defaultProps={{
            scenes: [
              {
                title: "Xin chào Remotion",
                subtitle: "Video được tạo bằng code + Claude",
                background: "#0f172a",
                color: "#f8fafc",
                durationInSeconds: 3,
              },
              {
                title: "Viết prompt → ra video",
                subtitle: "Dùng skill /make-video",
                background: "#4f46e5",
                color: "#ffffff",
                durationInSeconds: 3,
              },
            ],
          }}
        />
      </Folder>

      {/* VIDEOS: các video do /make-video tạo ra được đăng ký bên dưới */}
      <Composition
        id="CamVaTi"
        component={CamVaTi}
        durationInFrames={CAM_VA_TI_DURATION}
        fps={30}
        width={1920}
        height={1080}
      />
    </>
  );
};
