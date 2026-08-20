// SPDX-License-Identifier: MPL-2.0

//! Information of memory regions in the boot phase.
//!
use vstd::prelude::*;
use core::mem::swap;
use super::common::*;
use super::model::*;

verus! {

/// The type of initial memory regions that are needed for the kernel.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug)]
pub enum MemoryRegionType {
    /// Maybe points to an unplugged DIMM module. It's bad anyway.
    BadMemory = 0,
    /// In ACPI spec, this area needs to be preserved when sleeping.
    NonVolatileSleep = 1,
    /// Reserved by BIOS or bootloader, do not use.
    Reserved = 2,
    /// The place where kernel sections are loaded.
    Kernel = 3,
    /// The place where kernel modules (e.g. initrd) are loaded, could be reused.
    Module = 4,
    /// The memory region provided as the framebuffer.
    Framebuffer = 5,
    /// Once used in the boot phase. Kernel can reclaim it after initialization.
    Reclaimable = 6,
    /// Directly usable by the frame allocator.
    Usable = 7,
}

impl MemoryRegionType {
    pub open spec fn is_usable(&self) -> bool {
        if let Self::Reclaimable | Self::Usable = self { true }
        else { false }
    }

    pub open spec fn is_unusable(&self) -> bool {
        if let Self::Reclaimable | Self::Usable = self { false }
        else { true }
    }

    // Maps enum values to integers for comparison with MemRegionModel::typ
    pub open spec fn to_int(&self) -> int {
        match self {
            MemoryRegionType::BadMemory => 0,
            MemoryRegionType::NonVolatileSleep => 1,
            MemoryRegionType::Reserved => 2,
            MemoryRegionType::Kernel => 3,
            MemoryRegionType::Module => 4,
            MemoryRegionType::Framebuffer => 5,
            MemoryRegionType::Reclaimable => 6,
            MemoryRegionType::Usable => 7,
        }
    }
}

}

verus! {

/// The information of initial memory regions that the kernel needs.
/// Regions may overlap. The region must be page aligned.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug)]
pub struct MemoryRegion {
    pub base: usize,
    pub len: usize,
    pub typ: MemoryRegionType,
}

impl MemoryRegion {
    // A type invariant is a rule that must always be true for a type's valid objects.
    pub open spec fn inv(&self) -> bool {
        &&& self.base as int >= 0                                         // Base address must be non-negative
        &&& self.len as int >= 0                                          // Length must be non-negative
        &&& self.base as int + self.len as int <= MAX_PADDR as int       // From context: total region must fit within MAX_PADDR
    }

    // The real struct and the tracked struct are interrelated
    pub open spec fn relate(&self, state: &MemRegionModel) -> bool {
        &&& self.inv()
        &&& state.inv()
        &&& state.base == self.base as int                                // Base address mapping
        &&& state.len == self.len as int                                  // Length mapping
        &&& state.typ == self.typ.to_int()                                // Type mapping using helper function
        &&& state.end_addr == state.base + state.len                     // Derived field: end address
    }
}

impl MemoryRegion {
    #[cfg(FALSE)]
    fn gen_state(self) -> (res: (Self,))
    {
        (self,)
    }

    /// Constructs a valid memory region.
    #[cfg(FALSE)]
    pub fn new(
        base: usize, len: usize, typ: MemoryRegionType
    ) -> (res: (Self,))
    {
        MemoryRegion { base, len, typ }.gen_state()
    }

    /// Constructs a memory region where kernel sections are loaded.
    /// Most boot protocols do not mark the place where the kernel loads as unusable. In this case,
    /// we need to explicitly construct and append this memory region.
    #[cfg(FALSE)]
    pub fn kernel() -> (res: (Self,))
    {
        extern "C" {
            fn __kernel_start();
            fn __kernel_end();
        }
        MemoryRegion {
            base: __kernel_start as usize - kernel_loaded_offset(),
            len: __kernel_end as usize - __kernel_start as usize,
            typ: MemoryRegionType::Kernel,
        }.gen_state()
    }

    /// The physical address of the base of the region.
    #[cfg(FALSE)]
    pub fn base(
        &self
    ) -> (base: usize)
    {
        self.base
    }

    /// The length in bytes of the region.
    #[cfg(FALSE)]
    pub fn len(
        &self
    ) -> (len: usize)
    {
        self.len
    }

    /// Checks whether the region is empty
    #[cfg(FALSE)]
    pub fn is_empty(
        &self
    ) -> (is_empty: bool)
    {
        self.len == 0
    }

    /// The type of the region.
    #[cfg(FALSE)]
    pub fn typ(
        &self
    ) -> (typ: MemoryRegionType)
    {
        self.typ
    }

    /// Removes range `t` from self, resulting in 0, 1 or 2 truncated ranges.
    /// We need to have this method since memory regions can overlap.
    #[cfg(FALSE)]
    pub fn truncate(
        &self,
        t: &MemoryRegion
    ) -> (regions: Vec<(MemoryRegion,)>)
    {
        if self.base < t.base {
            if self.base + self.len > t.base {
                if self.base + self.len > t.base + t.len {
                    vec![MemoryRegion {
                        base: self.base,
                        len: t.base - self.base,
                        typ: self.typ,
                    }.gen_state(),
                    MemoryRegion {
                        base: t.base + t.len,
                        len: self.base + self.len - (t.base + t.len),
                        typ: self.typ,
                    }.gen_state()]
                } else {
                    vec![MemoryRegion {
                        base: self.base,
                        len: t.base - self.base,
                        typ: self.typ,
                    }.gen_state()]
                }
            } else {
                vec![(*self,)]
            }
        } else if self.base < t.base + t.len {
            if self.base + self.len > t.base + t.len {
                vec![MemoryRegion {
                    base: t.base + t.len,
                    len: self.base + self.len - (t.base + t.len),
                    typ: self.typ,
                }.gen_state()]
            } else {
                vec![]
            }
        } else {
            vec![(*self,)]
        }
    }
}

}

verus! {

#[cfg(FALSE)]
fn regions_split(
    regions: &[(MemoryRegion,)]
) -> (res: (Vec<(MemoryRegion,)>, Vec<(MemoryRegion,)>))
{
    let mut regions_usable = Vec::<(MemoryRegion,)>::new();
    let mut regions_unusable = Vec::<(MemoryRegion,)>::new();

    let mut i = 0;
    while i < regions.len()
    {
        let r = &regions[i];
        match r.0.typ {
            MemoryRegionType::Usable | MemoryRegionType::Reclaimable => {
                regions_usable.push(r.0.gen_state());
            }
            _ => {
                regions_unusable.push(r.0.gen_state());
            }
        }
        i = i + 1;
    }

    (regions_usable, regions_unusable)
}

#[cfg(FALSE)]
fn regions_append(
    mut regions_unusable: Vec<(MemoryRegion,)>,
    mut regions_usable: Vec<(MemoryRegion,)>,
) -> (res: Vec<(MemoryRegion,)>)
{
    let mut all_regions = regions_unusable;
    all_regions.append(&mut regions_usable);
    all_regions
}

#[cfg(FALSE)]
fn regions_trans(
    mut dst: Vec<(MemoryRegion,)>,
    mut src: Vec<(MemoryRegion,)>,
) -> (res: (Vec<(MemoryRegion,)>, Vec<(MemoryRegion,)>))
{
    (src, dst)
}

#[cfg(FALSE)]
fn non_overlapping_regions_from_inner(
    regions_unusable: &Vec<(MemoryRegion,)>,
    regions_usable: Vec<(MemoryRegion,)>,
) -> (res: Vec<(MemoryRegion,)>)
{
    // `regions_*` are 2 rolling vectors since we are going to truncate
    // the regions in a iterative manner.
    let mut regions_src = regions_usable;
    let mut regions_dst = Vec::<(MemoryRegion,)>::new();
    // Truncate the usable regions.
    let mut _i = 0;
    while _i < regions_unusable.len()
    {
        let mut _j = 0;
        while _j < regions_src.len()
        {
            let (r_usable,) = regions_src[_j].0.gen_state();
            let mut res_vec = r_usable.truncate(&regions_unusable[_i].0);

            // Append two region vectors
            while res_vec.len() > 0
            {
                let region = res_vec.pop().unwrap();
                regions_dst.push(region);
            }

            _j = _j + 1
        }
        regions_src.clear();

        let res = regions_trans(regions_src, regions_dst);
        regions_src = res.0;
        regions_dst = res.1;

        _i = _i + 1
    }

    regions_src
}

/// Truncates regions, resulting in a set of regions that does not overlap.
///
/// The truncation will be done according to the type of the regions, that
/// usable and reclaimable regions will be truncated by the unusable regions.
#[cfg(FALSE)]
pub fn non_overlapping_regions_from(
    regions: &[(MemoryRegion,)]
) -> (res: Vec<(MemoryRegion,)>)
{
    // We should later use regions in `regions_unusable` to truncate all
    // regions in `regions_usable`.
    // The difference is that regions in `regions_usable` could be used by
    // the frame allocator.
    let (mut regions_usable, mut regions_unusable) = regions_split(regions);

    // `regions_*` are 2 rolling vectors since we are going to truncate
    // the regions in a iterative manner.
    let mut regions_usable =
        non_overlapping_regions_from_inner(&regions_unusable, regions_usable);

    // Combine all the regions processed.
    regions_append(regions_unusable, regions_usable)
}

}