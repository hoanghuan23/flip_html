import {expect, it} from 'vitest';
import {framePoses} from './CharacterKitLibrary';
import type {KitImage} from './characterKitApi';

it('uses a common scale and baseline for poses, keeping the motion framing intact', () => {
  const pose = (bounds: [number, number, number, number]): KitImage => ({
    id: 'xeko', styleId: 'shared', format: 'png', name: '', filename: '', size: 0, createdAt: '', imageUrl: '',
    framing: {width: 768, height: 1024, bounds},
  });
  const standing = pose([186,166,340,710]);
  const nod = pose([163,314,457,580]);
  const motion: KitImage = {...pose([0,0,768,1024]), animation: {
    name: 'Walk', description: 'Walk', status: 'review_passed', sprite: '', manifest: '', loop: true, frames: [],
  }};
  const result = framePoses([standing,nod,motion]);
  expect(result[0].framing?.bounds).toEqual([127.5,166,457,710]);
  expect(result[1].framing?.bounds).toEqual([163,184,457,710]);
  expect(result[2]).toBe(motion);
  expect(nod.framing?.bounds[3]).toBe(580);
});
