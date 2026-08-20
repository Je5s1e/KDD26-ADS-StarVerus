use vstd::prelude::*;
use core::mem::size_of;
use core::ops::Range;
use crate::page::meta::MetaSlot;
use crate::page::meta::PagingLevel;

verus! {

pub type Paddr = u64;

pub type Vaddr = u64;

pub const PAGE_SIZE: u64 = 4096;

// TODO: parameterize the maximum physical address
pub const MAX_PADDR: u64 = 0x8000_0000;

pub const FRAME_METADATA_RANGE: Range<u64> = 0xffff_fe00_0000_0000..0xffff_ff00_0000_0000;

pub const META_SLOT_SIZE: u64 = 16;

pub const MAX_NR_PAGES: u64 = MAX_PADDR / PAGE_SIZE;

} // verus!
verus! {

global size_of MetaSlot == 16;

} // verus!
verus! {

/// Converts a physical address of a base page to the virtual address of the metadata slot.

#[cfg(FALSE)]
pub fn page_to_meta(paddr: Paddr) -> (res: Vaddr)
{
    let base = FRAME_METADATA_RANGE.start;
    let offset = paddr / PAGE_SIZE;
    base + offset * (size_of::<MetaSlot>() as u64)
}


#[cfg(FALSE)]
pub fn meta_to_page(vaddr: Vaddr) -> (res: Paddr)
{
    let base = FRAME_METADATA_RANGE.start;
    let offset = (vaddr - base) / (size_of::<MetaSlot>() as u64);
    offset * PAGE_SIZE
}

} // verus!