import {expect, it} from 'vitest';
import {framePoses} from './CharacterKitLibrary';
import type {KitImage} from './characterKitApi';

it('uses a common scale and baseline for a nod, keeping the GIF framing intact', () => {
  const pose = (bounds: [number, number, number, number]): KitImage => ({
    id: 'xeko', styleId: 'shared', format: 'png', name: '', filename: '', size: 0, createdAt: '', imageUrl: '',
    framing: {width: 768, height: 1024, bounds},
  });
  const standing = pose([186,166,340,710]);
  const nod = pose([163,314,457,580]);
  const gif = {...pose([0,0,768,1024]), format: 'gif'};
  const result = framePoses([standing,nod,gif]);
  expect(result[0].framing?.bounds).toEqual([127.5,166,457,710]);
  expect(result[1].framing?.bounds).toEqual([163,184,457,710]);
  expect(result[2]).toBe(gif);
  expect(nod.framing?.bounds[3]).toBe(580);
});
