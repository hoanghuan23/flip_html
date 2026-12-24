import {Line, Node, Path, Rect, Txt, type NodeProps, type TxtProps} from '@motion-canvas/2d';
import type {SignalValue, Vector2} from '@motion-canvas/core';

type Role = 'title' | 'value' | 'label' | 'note';
const typeScale: Record<Role, [number, number]> = {
  title: [68, 850],
  value: [72, 850],
  label: [36, 700],
  note: [26, 550],
};

export function CartoonText({role = 'label', ...props}: TxtProps & {role?: Role}) {
  const [fontSize, fontWeight] = typeScale[role];
  return <Txt fontFamily="Inter" fontSize={fontSize} fontWeight={fontWeight} {...props}/>;
}

interface CardProps extends NodeProps {
  width: number;
  height: number;
  label: string;
  value: SignalValue<string>;
  surface: string;
  outline: string;
  ink: string;
  radius?: number;
}

export function CartoonCard({width, height, label, value, surface, outline, ink,
  radius = 22, ...props}: CardProps) {
  return <Node {...props}>
    <Rect width={width} height={height} radius={radius} fill={surface} stroke={outline} lineWidth={3}>
      <CartoonText role="label" text={label} y={-height * .25}
        fontSize={Math.min(36, height * .20)} fill={ink}/>
      <CartoonText role="value" text={value} y={height * .16}
        fontSize={Math.min(72, height * .41)} fill={ink}/>
    </Rect>
  </Node>;
}

type Point = [number, number] | Vector2;

export function CartoonArrow({from, to, color, strokeWidth = 6, ...props}: NodeProps & {
  from: Point; to: Point; color: string; strokeWidth?: number;
}) {
  return <Node {...props}>
    <Line points={[from, to]} stroke={color} lineWidth={strokeWidth} lineCap="round"
      endArrow arrowSize={strokeWidth * 3}/>
  </Node>;
}

export function CartoonIcon({path, fill, stroke, strokeWidth = 0, ...props}: NodeProps & {
  path: string; fill: string; stroke?: string; strokeWidth?: number;
}) {
  return <Node {...props}>
    <Path data={path} fill={fill} stroke={stroke} lineWidth={strokeWidth} lineJoin="round" lineCap="round"/>
  </Node>;
}
